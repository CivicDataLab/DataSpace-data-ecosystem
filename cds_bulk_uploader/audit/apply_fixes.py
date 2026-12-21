"""Apply the planned fixes through the DataKeep Django admin change form, one dataset at a time.

Reads out/fix_changes.json (build_fix_changes.py). For each chosen dataset it:
  1. reads the change form, the metadata items and the resources fresh;
  2. refuses unless every form field still equals the plan's "before" and the metadata items are the ones the
     plan read, so a dataset someone else edited is skipped and reported;
  3. writes a backup to out/fix_backups/<id>.json (form values, metadata rows, resource ids; no tokens);
  4. posts the plan's form_after with a fresh CSRF token and _save, as the browser would;
  5. accepts only a redirect with Django's "was changed successfully" message;
  6. reads everything again: the form must equal form_after (Django trims leading and trailing spaces), and
     the metadata items and resources must be exactly as before;
  7. logs everything: what changed and why, the form as read, as sent and as read back, the platform's answer
     (redirects, messages, errors) and the admin history entry; one line per action in out/fix_log.jsonl and
     each dataset's full record in out/fix_log/<id>.json. No tokens or cookies.
It stops at the first unexpected answer. Without --go it only reads and shows what it would send.

    python apply_fixes.py --ids 501422ec              # read only: show the changes
    python apply_fixes.py --ids 501422ec --go         # send
    python apply_fixes.py --next 10 --go              # the next 10 not yet applied, held ones left out
    python apply_fixes.py --rollback 501422ec --go    # post the backup's form back
    python apply_fixes.py --plan out/fix_changes_2026-12-21.json --ids 2e97e3e2    # another plan, same steps
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urljoin

import admin_client
import plan_fixes
from admin_client import ReadOnlyAdmin
from dump_all import changelist, text_of

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
PLAN = OUT / "fix_changes.json"
BACKUPS = OUT / "fix_backups"
LOG = OUT / "fix_log.jsonl"
PER_DATASET = OUT / "fix_log"
CHANGE = re.compile(r"^/admin/api/dataset/[0-9a-f-]{36}/change/$")
MULTI = {"tags", "sectors", "geographies"}
admin_client.PAUSE_SECONDS = 1.0


class FormWriter(ReadOnlyAdmin):
    """The read-only admin client, plus one write: posting a dataset's change form."""

    def post_change_form(self, path: str, data: list[tuple[str, str]]) -> object:
        if not CHANGE.match(path):
            raise RuntimeError(f"refusing to post to {path}")
        self._pace()
        url = urljoin(self.base, path)
        body = urlencode(data)  # repeated keys for multi-selects, as a browser sends them
        return self.http.post(path, content=body.encode(), headers={
            "Referer": url, "Origin": self.base, "Content-Type": "application/x-www-form-urlencoded"})


class LiveReader:
    """dump_all.changelist reads through this: always live, nothing cached."""

    def __init__(self, admin: ReadOnlyAdmin) -> None:
        self.admin = admin

    def page(self, name: str, path: str, **params: str) -> str:
        return self.admin.get(path, **params).text


def log(entry: dict) -> None:
    """One line per action in out/fix_log.jsonl, and the dataset's whole history in out/fix_log/<id>.json."""
    entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with LOG.open("a") as out:
        out.write(json.dumps(entry, ensure_ascii=False) + "\n")
    PER_DATASET.mkdir(parents=True, exist_ok=True)
    file = PER_DATASET / f"{entry['dataset_id']}.json"
    history = json.loads(file.read_text()) if file.exists() else []
    history.append(entry)
    file.write_text(json.dumps(history, ensure_ascii=False, indent=1))


def done_ids() -> set[str]:
    if not LOG.exists():
        return set()
    state: dict[str, str] = {}
    for line in LOG.read_text().splitlines():
        e = json.loads(line)
        state[e["dataset_id"]] = e["action"]
    return {d for d, a in state.items() if a == "applied"}


def same(a: dict, b: dict) -> list[str]:
    """Fields that differ, multi-selects compared as sets, text compared as Django stores it (trimmed)."""
    diff = []
    for k in plan_fixes.FORM_FIELDS:
        x, y = a.get(k), b.get(k)
        if k in MULTI:
            x, y = sorted(x or []), sorted(y or [])
        elif isinstance(x, str) and isinstance(y, str):
            x, y = x.strip(), y.strip()
        if x != y:
            diff.append(k)
    return diff


def read_state(admin: FormWriter, did: str) -> dict:
    page = admin.get(f"/admin/api/dataset/{did}/change/").text
    form = plan_fixes.parse_form(page)
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page)
    if form is None or not token:
        raise RuntimeError(f"{did}: change form not readable")
    reader = LiveReader(admin)
    meta = changelist(reader, "", "/admin/api/datasetmetadata/", "datasetmetadata", dataset__id__exact=did)
    res = changelist(reader, "", "/admin/api/resource/", "resource", dataset__id__exact=did)
    return {"form": form, "token": token.group(1),
            "metadata": sorted([m["id"], m["cells"].get("metadata_item", ""), m["cells"].get("value", "")]
                               for m in meta),
            "resources": sorted(r["id"] for r in res)}


def latest_history(admin: FormWriter, did: str) -> str:
    page = admin.get(f"/admin/api/dataset/{did}/history/").text
    rows = re.findall(r"<tr>([\s\S]*?)</tr>", page)
    if len(rows) < 2:
        return ""
    cells = [text_of(c) for c in re.findall(r"<t[hd][^>]*>([\s\S]*?)</t[hd]>", rows[-1])]
    return " | ".join(c for c in cells if "@" not in c)  # date and action; the account is left out


def post(admin: FormWriter, did: str, form: dict, token: str) -> dict:
    """Post the form; return what the platform answered (no tokens, no cookies). Raises on anything unexpected."""
    data: list[tuple[str, str]] = [("csrfmiddlewaretoken", token)]
    for k in plan_fixes.FORM_FIELDS:
        v = form[k]
        data += [(k, x) for x in v] if isinstance(v, list) else [(k, v)]
    data.append(("_save", "Save"))
    started = time.monotonic()
    response = admin.post_change_form(f"/admin/api/dataset/{did}/change/", data)
    answer = {
        "seconds": round(time.monotonic() - started, 2),
        "redirects": [{"status": r.status_code, "to": r.headers.get("location", "")} for r in response.history],
        "status": response.status_code,
        "final_path": response.url.path,
        "messages": [text_of(m) for m in re.findall(r'<ul class="messagelist">([\s\S]*?)</ul>', response.text)],
        "errors": [text_of(m) for m in re.findall(
            r'<(?:p class="errornote"|ul class="errorlist[^"]*")>([\s\S]*?)</(?:p|ul)>', response.text)],
        "fields_sent": [k for k, _ in data if k != "csrfmiddlewaretoken"],
    }
    if response.status_code != 200 or not response.history or response.history[0].status_code != 302:
        raise PostError(f"{did}: no redirect after saving (HTTP {response.status_code})", answer)
    if "/admin/login/" in str(response.url):
        raise PostError(f"{did}: sent to the login page", answer)
    if not any("was changed successfully" in m for m in answer["messages"]):
        raise PostError(f"{did}: no success message after saving", answer)
    return answer


class PostError(RuntimeError):
    def __init__(self, message: str, answer: dict) -> None:
        super().__init__(message)
        self.answer = answer


def summary(before: dict, after: dict) -> str:
    parts = []
    for k in same(before, after):
        parts.append(f"{k}: {str(before[k])[:70]!r} -> {str(after[k])[:110]!r}")
    return "\n    ".join(parts) or "(nothing)"


def apply_one(admin: FormWriter, entry: dict, go: bool) -> str:
    did = entry["dataset_id"]
    record = {
        "dataset_id": did,
        "title_before": entry["before"]["title"],
        "admin_url": entry["admin_url"],
        "sheet_rows": entry["sheet_rows"],
        "changes": entry["changes"],
        "sources": entry["sources"],
        "warnings": entry["warnings"],
    }
    planned_before = _form_of(entry["before"])
    state = read_state(admin, did)
    record["live_before"] = {"form": state["form"], "metadata": state["metadata"], "resources": state["resources"]}
    drift = same(state["form"], planned_before)
    plan_meta = sorted([m["admin_row_id"], m["item"], m["value"]] for m in entry["before"]["metadata"])
    live_meta = sorted([r[0], re.sub(r" \([A-Z_]+\)$", "", r[1]), r[2]] for r in state["metadata"])
    if drift or live_meta != plan_meta or len(state["resources"]) != entry["before"]["files"]:
        why = f"changed on the platform since the plan was read: {drift or 'metadata or resources'}"
        log({**record, "action": "skipped", "detail": why})
        print(f"  SKIP {did}: {why}")
        return "skipped"
    print(f"  {did}  {entry['before']['title']}\n    {summary(state['form'], entry['form_after'])}")
    if not go:
        return "shown"
    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / f"{did}.json"
    if not backup.exists():  # keep the first backup: the state before any change by this script
        backup.write_text(json.dumps({"read": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                      "form": state["form"], "metadata": state["metadata"],
                                      "resources": state["resources"]}, ensure_ascii=False, indent=1))
    record["backup"] = str(backup.relative_to(HERE))
    record["form_sent"] = entry["form_after"]
    try:
        record["response"] = post(admin, did, entry["form_after"], state["token"])
    except PostError as error:
        log({**record, "action": "failed", "detail": str(error), "response": error.answer})
        raise
    except Exception as error:  # noqa: BLE001 - logged, then stop
        log({**record, "action": "failed", "detail": f"{type(error).__name__}: {error}"[:500]})
        raise
    time.sleep(1)
    after = read_state(admin, did)
    record["live_after"] = {"form": after["form"], "metadata": after["metadata"], "resources": after["resources"]}
    wrong = same(after["form"], entry["form_after"])
    record["checks"] = {
        "form_equals_sent": not wrong,
        "fields_differing": wrong,
        "fields_changed_on_platform": same(state["form"], after["form"]),
        "metadata_unchanged": after["metadata"] == state["metadata"],
        "resources_unchanged": after["resources"] == state["resources"],
        "still_published": after["form"]["status"] == "PUBLISHED",
    }
    record["admin_history"] = latest_history(admin, did)
    ok = (not wrong and record["checks"]["metadata_unchanged"] and record["checks"]["resources_unchanged"]
          and record["checks"]["still_published"])
    log({**record, "action": "applied" if ok else "failed"})
    if not ok:
        raise RuntimeError(f"{did}: check after saving failed: {record['checks']}; backup in {backup}")
    print(f"    saved and checked; platform says: {'; '.join(record['response']['messages'])[:160]}")
    print(f"    admin history: {record['admin_history']}")
    return "applied"


def rollback(admin: FormWriter, did: str, entry: dict, go: bool) -> None:
    backup = json.loads((BACKUPS / f"{did}.json").read_text())
    state = read_state(admin, did)
    if same(state["form"], entry["form_after"]):
        raise RuntimeError(f"{did}: the platform no longer holds the applied values; not rolling back")
    print(f"  ROLLBACK {did}\n    {summary(state['form'], backup['form'])}")
    if not go:
        return
    response = post(admin, did, backup["form"], state["token"])
    after = read_state(admin, did)
    wrong = same(after["form"], backup["form"])
    log({"dataset_id": did, "action": "rolled back" if not wrong else "rollback failed",
         "form_before_rollback": state["form"], "form_sent": backup["form"], "response": response,
         "form_after_rollback": after["form"], "fields_differing": wrong,
         "admin_history": latest_history(admin, did)})
    if wrong:
        raise RuntimeError(f"{did}: rollback did not restore the form ({wrong})")
    print("    restored")


def _form_of(rec: dict) -> dict:
    import build_fix_changes
    return build_fix_changes.form_of(rec)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    pick = parser.add_mutually_exclusive_group(required=True)
    pick.add_argument("--ids", nargs="+", help="dataset ids or unique prefixes")
    pick.add_argument("--next", type=int, help="the next N datasets not yet applied (held ones left out)")
    pick.add_argument("--rollback", nargs="+", help="dataset ids or prefixes to restore from their backup")
    parser.add_argument("--go", action="store_true", help="send; without it, only read and show")
    parser.add_argument("--plan", type=Path, default=PLAN, help=f"the plan to send (default {PLAN.relative_to(HERE)})")
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text())
    entries = {e["dataset_id"]: e for e in plan["datasets"] if e["changes"]}

    def resolve(prefixes: list[str]) -> list[str]:
        out = []
        for p in prefixes:
            found = [d for d in entries if d.startswith(p)]
            if len(found) != 1:
                raise SystemExit(f"{p}: matches {len(found)} datasets with changes")
            out.append(found[0])
        return out

    admin = FormWriter()
    admin.sign_in()
    if args.rollback:
        for did in resolve(args.rollback):
            rollback(admin, did, entries[did], args.go)
        return
    if args.ids:
        chosen = resolve(args.ids)
        held = [d for d in chosen if entries[d]["hold"]]
        if held:
            raise SystemExit(f"held, not sent: {held}")
    else:
        done = done_ids()
        chosen = [d for d, e in entries.items() if not e["hold"] and d not in done][: args.next]
    print(f"{'Sending' if args.go else 'Reading only (no --go)'}: {len(chosen)} dataset(s) on {admin.base}")
    counts: dict[str, int] = {}
    for did in chosen:
        result = apply_one(admin, entries[did], args.go)
        counts[result] = counts.get(result, 0) + 1
    print(counts)


if __name__ == "__main__":
    main()
