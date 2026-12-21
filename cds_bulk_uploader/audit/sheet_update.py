"""What to write back to the audit sheet's "Before & After" tab after applying the fixes (offline).

Reads out/before_after.json (the tab's rows), out/fix_changes.json (the plan), out/fix_log.jsonl (what was
applied), the 2026-12-18 dump, extra_fixes.json and period_decisions.json. Writes out/sheet_update.json:
  - after: {row: value} for After cells that now hold what was applied (blank Afters written, periods added);
  - columns: {row: [found by, status, note]} for three new columns, G to I;
  - new_rows: rows for the bottom of the tab, A to J: titles changed only by the file checks, and file-check
    findings for a dataset and field the tab has no row for;
  - links: {row: url} for column J, each dataset's public page on CivicDataSpace (by id, so it outlives a
    title change; the site redirects it to its own address).

"Found by" tells the metadata audit (the tab's own rows) from the file checks (reading the downloaded files).
A finding about a dataset and field the tab already has goes in that row's Note, not in a new row.

    python sheet_update.py
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
DAY = "2026-12-18"
APPLIED = f"Applied {DAY}"
META, FILES, BOTH = "Metadata audit", "File check", "Metadata audit + file check"
TIER_WORDS = {
    "A": "Added the time period, from the files",
    "B": "Corrected the time period, from the whole file",
    "C": "Wrote the period as financial years",
    "D": "Added the budget year as the period",
}
DATA_PROBLEMS = {"9ad84b03", "bdf543fd"}  # period decisions that are really data problems
PARIKSHA = ("Two datasets would both be 'Microsoft PARIKSHA, India', and they hold the same file "
            "(pariskha_prompts_combined.csv): one made 2025-12-09 without an organisation, the other 2026-05-22 under "
            "CivicDataLab. Keep one, or tell them apart")
LINK = "https://civicdataspace.in/datasets/{}"
SHA_NOTE = ("For 442 of the 499 files downloaded, the SHA-256 the platform stores does not match the file; sizes "
            "match exactly and the files open, so the platform computes the hash differently")


def plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def joined(*parts: str) -> str:
    return "; ".join(p.strip().rstrip(".; ") for p in parts if p and p.strip())


def main() -> None:
    rows = {r["row"]: r for r in json.loads((OUT / "before_after.json").read_text())["rows"]}
    plan = json.loads((OUT / "fix_changes.json").read_text())
    entries = {e["dataset_id"]: e for e in plan["datasets"]}
    state: dict[str, dict] = {}
    for line in (OUT / "fix_log.jsonl").read_text().splitlines():
        e = json.loads(line)
        state[e["dataset_id"]] = e
    decisions = json.loads((HERE / "period_decisions.json").read_text())["decisions"]
    dump = {d["id"]: d for d in json.loads((OUT / f"dump-{DAY}" / "dump.json").read_text())["datasets"]}
    extra = json.loads((HERE / "extra_fixes.json").read_text())["fixes"]

    def org_of(did: str) -> str:
        name = (dump[did].get("organization") or {}).get("name", "") if did in dump else ""
        return "-" if not name or set(name) == {"-"} else name

    def by_prefix(table: dict, did: str) -> dict:
        return next((v for k, v in table.items() if did.startswith(k)), {})

    def title_now(did: str) -> str:
        e = entries.get(did)
        return e["after"]["title"] if e and state.get(did, {}).get("action") == "applied" else dump[did]["title"]

    def geographies(did: str) -> str:
        names = [re.sub(r"\((\w+)\)$", lambda m: f"({m.group(1).title()})", g["name"])
                 for g in dump[did]["geographies"]]
        return ", ".join(names) or "(none)"

    after_cells: dict[int, str] = {}
    columns: dict[int, list[str]] = {}
    for n, r in sorted(rows.items()):
        did = r.get("dataset_id", "")
        e = entries.get(did)
        field = {"Title": "title", "Description": "description", "Geography": "geographies"}[r["field"]]
        applied = state.get(did, {}).get("action") == "applied"
        if e and e["hold"] and field in e["changes"]:
            note = PARIKSHA if "PARIKSHA" in e["after"]["title"] else e["hold"]
            columns[n] = [META, "Held", note]
            continue
        if not e or field not in e["changes"]:
            fix = by_prefix(extra, did)
            if field == "geographies":
                columns[n] = [META, "Left as is", "No geography: left as it is (decided 2026-12-18)"]
            elif fix.get("hold"):
                columns[n] = [BOTH, "Held", fix["hold"]]
            else:
                columns[n] = [META, "Not changed", ""]
            continue
        if not applied:
            columns[n] = [META, "Not applied", state.get(did, {}).get("detail", "")]
            continue
        found, notes = META, []
        if field == "title":
            final = e["after"]["title"]
            for s in e["sources"]:
                if s["field"] != "title" or s["source"] == "sheet":
                    continue
                found = BOTH
                if s["source"].startswith("written"):
                    notes.append(f"Written from the files: {s.get('evidence', '')}")
                else:
                    tier = re.search(r"tier (\w+)", s["source"]).group(1)
                    notes.append(f"{TIER_WORDS[tier]}: {s.get('evidence', '')}")
            if final != r["after"]:
                if r["after"].strip():
                    notes.insert(0, f"The sheet's After was \"{r['after']}\"")
                after_cells[n] = final
        elif field == "description":
            final = plain(e["after"]["description"])
            if final != r["after"]:
                after_cells[n] = final
                found = BOTH
                notes.append("Written from the files")
        columns[n] = [found, APPLIED, joined(*notes)]

    # titles changed only by the file checks: the tab has no row for them
    index = {(r.get("dataset_id"), r["field"]): n for n, r in rows.items()}
    new_rows: list[list[str]] = []
    for did, e in sorted(entries.items(), key=lambda x: x[1]["before"]["title"].casefold()):
        if "title" not in e["changes"] or (did, "Title") in index:
            continue
        s = next(s for s in e["sources"] if s["field"] == "title")
        tier = re.search(r"tier (\w+)", s["source"]).group(1)
        applied = state.get(did, {}).get("action") == "applied"
        new_rows.append([e["before"]["title"], org_of(did), "Title", e["before"]["title"], e["after"]["title"],
                         TIER_WORDS[tier], FILES, APPLIED if applied else "Not applied", s.get("evidence", ""),
                         LINK.format(did)])
        index[(did, "Title")] = -len(new_rows)  # negative: a new row, by position

    # file-check findings: into the dataset's row when the tab has one, else a new row
    def cells(n: int) -> list[str]:
        return columns[n] if n > 0 else new_rows[-n - 1][6:9]

    def add(did: str, field: str, text: str, *, proposal: str = "", status: str = "To check",
            found: str = FILES, before: str = "", new_field: str = "") -> None:
        n = index.get((did, field))
        if n is not None:
            c = cells(n)
            if status == "Note":
                c[2] = joined(c[2], text)
                return
            if found == FILES and c[0] == META:
                c[0] = BOTH
            label = "Check" if status == "To check" else "To decide"
            if text in c[2]:  # the evidence is already in the note
                c[2] = joined(c[2], f"{label}: proposed title: {proposal}" if proposal else "")
            else:
                c[2] = joined(c[2], f"{label}: {text}", f"proposed title: {proposal}" if proposal else "")
            if c[1] == APPLIED:
                c[1] = f"{APPLIED}; {status.lower()}"
            return
        new_rows.append([dump[did]["title"] if did in dump else did, org_of(did), new_field or field, before,
                         proposal, text, found, status, "", LINK.format(did)])

    for did, e in entries.items():
        fix = by_prefix(extra, did)
        proposals = list(e["proposals_not_applied"])
        if fix.get("warning"):
            match = next((p for p in proposals if p["why"] == fix["warning"]), None)
            if match:
                proposals.remove(match)
            add(did, "Title", fix["warning"], proposal=match["value"] if match else "")
        if fix.get("hold"):
            proposals = [p for p in proposals if not p["source"].startswith("sheet row")]
        for p in proposals:
            why = p["why"]
            if "tier dash" in p["source"] or "tier keep" in p["source"]:
                continue
            if p["source"].startswith("sheet row") and why == "a more precise title":
                why = fix.get("evidence", why)
            status = "To check" if any(did.startswith(x) for x in DATA_PROBLEMS) else "To decide"
            add(did, "Title", why, proposal=p.get("value", ""), status=status, before=title_now(did))
    for prefix, dec in decisions.items():
        did = next((d for d in dump if d.startswith(prefix) and dump[d]["status"] == "PUBLISHED"), None)
        if not did:
            continue
        if prefix in DATA_PROBLEMS and not dec.get("proposal"):
            add(did, "Title", dec["reason"], new_field="Files")
        elif dec["tier"] in ("keep", "dash"):
            reason = re.sub(r"^only the dash;?\s*(note )?", "", dec["reason"])
            if reason:  # a dash-only change with nothing else to say is not worth a row
                add(did, "Title", f"Title kept: {reason}", status="Note", before=title_now(did))

    # geographies that look wrong, for datasets the tab has no geography row for
    for did, d in sorted(dump.items(), key=lambda x: x[1]["title"].casefold()):
        if d["status"] != "PUBLISHED" or (did, "Geography") in index:
            continue
        names = [g["name"] for g in d["geographies"]]
        why = ""
        if "India (COUNTRY)" in names and len(names) > 1:
            why = "India is listed together with places inside it"
        elif did.startswith("2e97e3e2"):
            why = "Dogri is spoken mainly in Jammu and Kashmir, but the geography is Himachal Pradesh"
        elif did.startswith("dac6114c"):
            why = "Multilingual Indian data, but the geography is Odisha only"
        elif did.startswith("3e6f107d"):
            why = "North Eastern Region, but Tripura is missing"
        if why:
            add(did, "Geography", why, found=META, before=geographies(did))

    new_rows.append(["All datasets", "-", "Files", "", "", SHA_NOTE, FILES, "For the DataSpace team", "", ""])
    order = {APPLIED: 0, "To decide": 1, "To check": 2, "Note": 3}
    new_rows.sort(key=lambda r: (order.get(r[7], 9), r[2] != "Title", r[0].casefold()))

    links = {n: LINK.format(r["dataset_id"]) for n, r in sorted(rows.items()) if r.get("dataset_id")}
    result = {"after": after_cells, "columns": columns, "new_rows": new_rows, "links": links}
    (OUT / "sheet_update.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    counts: dict[str, int] = {}
    for c in [*columns.values(), *(r[6:9] for r in new_rows)]:
        key = f"{c[0]} / {c[1]}"
        counts[key] = counts.get(key, 0) + 1
    print(f"After cells to fill {len(after_cells)}; new rows {len(new_rows)}")
    for k, v in sorted(counts.items()):
        print(f"  {v:4}  {k}")


if __name__ == "__main__":
    main()
