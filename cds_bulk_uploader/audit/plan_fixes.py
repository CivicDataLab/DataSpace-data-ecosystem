"""Dry run: what applying the "Before & after" tab of the audit sheet would change, offline.

Reads out/before_after.json (the tab's rows, with each row's dataset id taken from its Admin link) and the
2026-12-15 snapshot (out/metadata.json, out/raw/datasets/<id>.html). Sends nothing anywhere, signs in nowhere.

For each row it decides: apply, skip (no After), stale (Before is not what the snapshot holds) or blocked (the
After can't be saved as given). Rows for one dataset are combined into one save, and the admin change form that save
would send is rebuilt from the cached page, so the dry run shows exactly which form fields change.

Writes out/fix_plan.json (the saves, for a later apply step) and out/fix_dry_run.xlsx (Rows, Saves, Summary).
To refresh the input from a downloaded copy of the sheet (File > Download > .xlsx keeps the links):
    python plan_fixes.py --xlsx path/to/sheet.xlsx
"""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

import check_titles

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
INPUT = OUT / "before_after.json"
SNAPSHOT = OUT / "metadata.json"
PAGES = OUT / "raw" / "datasets"
PLAN = OUT / "fix_plan.json"
REPORT = OUT / "fix_dry_run.xlsx"
HOST = "api.datakeep.civicdays.in"
ADMIN_PATH = re.compile(r"^/admin/api/dataset/([0-9a-f-]{36})/change/$")
FIELDS = ("Title", "Geography", "Description")
# Every field of the Dataset admin form (DataSpaceBackend api/admin.py DatasetAdmin, all model fields).
FORM_FIELDS = ("title", "description", "slug", "organization", "user", "dataspace", "tags", "status",
               "sectors", "geographies", "access_type", "license", "dataset_type")
MULTI = {"tags", "sectors", "geographies"}
GEO = re.compile(r"\s*([^,()]+?)\s*\((State|Country|Region)\)\s*(?:,|$)")


def read_xlsx(path: Path) -> list[dict]:
    from openpyxl import load_workbook

    ws = load_workbook(path)["Before & after"]
    head = [c.value for c in ws[1]]
    want = ["Dataset", "Organisation", "Field", "Before", "After", "What changed", "Admin link"]
    if head[:7] != want:
        raise SystemExit(f"unexpected header {head[:7]}, wanted {want}")
    rows = []
    for n, cells in enumerate(ws.iter_rows(min_row=2), 2):
        values = [("" if c.value is None else str(c.value)) for c in cells[:7]]
        if not any(values[:5]):
            continue
        link = cells[6].hyperlink.target if cells[6].hyperlink else ""
        rows.append(dict(zip(["dataset", "organisation", "field", "before", "after", "what_changed"], values[:6], strict=True),
                         row=n, admin_url=link or ""))
    return rows


def dataset_id(url: str) -> str | None:
    parsed = urlparse(url)
    match = ADMIN_PATH.match(parsed.path)
    return match.group(1) if parsed.hostname == HOST and match else None


def parse_form(page: str) -> dict[str, str | list[str]] | None:
    """The values the admin change form holds, as a browser would send them; None if a field is missing."""
    form = re.search(r'<form[^>]*id="dataset_form"[\s\S]*?</form>', page)
    if not form:
        return None
    values: dict[str, str | list[str]] = {}
    for attrs in re.findall(r"<input\b([^>]*)>", form.group(0)):
        name = re.search(r'name="([^"]*)"', attrs)
        kind = re.search(r'type="([^"]*)"', attrs)
        if name and name.group(1) in FORM_FIELDS and (kind and kind.group(1)) == "text":
            value = re.search(r'value="([^"]*)"', attrs)
            values[name.group(1)] = html.unescape(value.group(1)) if value else ""
    for name, block in re.findall(r'<select[^>]*name="([^"]*)"[^>]*>([\s\S]*?)</select>', form.group(0)):
        chosen = [html.unescape(v) for v in re.findall(r'<option value="([^"]*)"[^>]*\bselected\b', block)]
        values[name] = chosen if name in MULTI else (chosen[0] if chosen else "")
    return values if all(f in values for f in FORM_FIELDS) else None


def geo_label(geo: dict) -> str:
    return f"{geo['name']} ({geo['type'].title()})"


def parse_geographies(text: str, by_label: dict[str, str]) -> tuple[list[str], list[str]]:
    """(ids, names not on the platform) for 'Assam (State), India (Country)' or '(none)'."""
    text = text.strip()
    if text in ("", "(none)"):
        return [], []
    found = GEO.findall(text)
    rebuilt = ", ".join(f"{name} ({kind})" for name, kind in found)
    if rebuilt != text:
        return [], [f"can't read '{text}'"]
    labels = [f"{name} ({kind})" for name, kind in found]
    return [by_label[label] for label in labels if label in by_label], [label for label in labels if label not in by_label]


def ready_to_republish(d: dict) -> list[str]:
    """What DataSpace's publishDataset would refuse for (api/services/publish_requirements.py)."""
    missing = []
    if not d["resources"]:
        missing.append("no files")
    if not d["description"].strip():
        missing.append("no description")
    if not d["sectors"]:
        missing.append("no sector")
    if not d["tags"]:
        missing.append("no tags")
    if not d["license"]:
        missing.append("no licence")
    return missing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--xlsx", type=Path, help="read the tab from a downloaded .xlsx instead")
    args = parser.parse_args()
    if args.xlsx:
        rows = read_xlsx(args.xlsx)
        INPUT.write_text(json.dumps({"source": str(args.xlsx), "rows": rows}, ensure_ascii=False, indent=1))
    else:
        rows = json.loads(INPUT.read_text())["rows"]

    snapshot = json.loads(SNAPSHOT.read_text())
    datasets = {d["id"]: d for d in snapshot["datasets"]}
    geos = snapshot["geographies"]
    by_label = {geo_label(g): gid for gid, g in geos.items()}

    out_rows: list[dict] = []
    saves: dict[str, dict] = {}
    for r in rows:
        did = dataset_id(r["admin_url"])
        d = datasets.get(did or "")
        result = {**{k: r[k] for k in ("row", "dataset", "organisation", "field", "before", "after", "what_changed")},
                  "dataset_id": did or "", "snapshot_value": "", "action": "", "reason": "", "warnings": ""}
        out_rows.append(result)
        after = r["after"].strip()

        def decide(action: str, reason: str = "", result: dict = result) -> None:
            result["action"], result["reason"] = action, reason

        if r["field"] not in FIELDS:
            decide("blocked", f"unknown field '{r['field']}'")
            continue
        if not did:
            decide("blocked", f"Admin link is not a {HOST} dataset link")
            continue
        if not d:
            decide("blocked", "dataset not in the 2026-12-15 snapshot")
            continue
        if r["field"] == "Title":
            result["snapshot_value"] = d["title"]
        elif r["field"] == "Description":
            result["snapshot_value"] = d["description_html"]
        else:
            result["snapshot_value"] = ", ".join(sorted(geo_label(geos[g]) for g in d["geographies"])) or "(none)"
        if not after:
            decide("skip", "no After: needs source info")
            continue
        if d["status"] != "PUBLISHED":
            decide("blocked", f"snapshot status {d['status']}")
            continue
        if r["dataset"] != d["title"]:
            result["warnings"] = "Dataset column differs from the snapshot title"

        page = (PAGES / f"{did}.html")
        form = parse_form(page.read_text()) if page.exists() else None
        if form is None:
            decide("blocked", "no cached admin form to rebuild the save from")
            continue
        save = saves.setdefault(did, {
            "dataset_id": did, "admin_url": r["admin_url"], "organisation": d["organization"],
            "title": d["title"], "rows": [], "changes": {}, "form_before": form,
            "republish_blockers": ready_to_republish(d),
        })

        if r["field"] == "Title":
            if r["before"] != d["title"]:
                decide("stale", "Before is not the title in the snapshot")
                continue
            if form["title"] != d["title"]:
                decide("blocked", "cached form title differs from the snapshot")
                continue
            if after == d["title"]:
                decide("skip", "After is the same as now")
                continue
            if len(after) > check_titles.MAX_DATASPACE_TITLE_CHARS:
                decide("blocked", f"{len(after)} characters, over DataSpace's {check_titles.MAX_DATASPACE_TITLE_CHARS}")
                continue
            if after != r["after"]:
                result["warnings"] = "; ".join(filter(None, [result["warnings"], "After has outer spaces (trimmed)"]))
            flags = check_titles.check(after)
            notes = [f"{k}: {v}" for k, v in flags.items() if k in ("too_long", "full_stop", "forbidden_chars", "spacing", "placeholder")]
            if notes:
                result["warnings"] = "; ".join(filter(None, [result["warnings"], *notes]))
            save["changes"]["title"] = {"from": d["title"], "to": after}
            save["rows"].append(r["row"])
            decide("apply")
        elif r["field"] == "Geography":
            before_ids, before_unknown = parse_geographies(r["before"], by_label)
            if before_unknown or sorted(before_ids) != sorted(d["geographies"]):
                decide("stale", "Before is not the geography in the snapshot")
                continue
            after_ids, unknown = parse_geographies(after, by_label)
            if unknown:
                decide("blocked", "not a platform place: " + ", ".join(unknown))
                continue
            if sorted(after_ids) == sorted(d["geographies"]):
                decide("skip", "After is the same as now")
                continue
            if sorted(form["geographies"]) != sorted(d["geographies"]):
                decide("blocked", "cached form geographies differ from the snapshot")
                continue
            save["changes"]["geographies"] = {
                "from": sorted(d["geographies"], key=int), "to": sorted(after_ids, key=int),
                "from_names": r["before"], "to_names": after,
            }
            save["rows"].append(r["row"])
            decide("apply")
        else:
            decide("blocked", "description changes are not planned (none in the sheet has an After)")

    saves = {k: v for k, v in saves.items() if v["changes"]}

    # Titles after the change: duplicates among them, and with titles left as they are.
    final = {did: (saves[did]["changes"]["title"]["to"] if did in saves and "title" in saves[did]["changes"] else d["title"])
             for did, d in datasets.items()}
    groups: dict[str, list[str]] = defaultdict(list)
    for did, title in final.items():
        groups[check_titles.norm(title)].append(did)
    for row in out_rows:
        if row["action"] == "apply" and row["field"] == "Title":
            twins = [x for x in groups[check_titles.norm(row["after"])] if x != row["dataset_id"]]
            if twins:
                row["warnings"] = "; ".join(filter(None, [row["warnings"], f"same title as {len(twins)} other dataset(s) after the change"]))

    plan = []
    for save in saves.values():
        form_after = dict(save["form_before"])
        if "title" in save["changes"]:
            form_after["title"] = save["changes"]["title"]["to"]
        if "geographies" in save["changes"]:
            form_after["geographies"] = save["changes"]["geographies"]["to"]
        changed = [f for f in FORM_FIELDS if form_after[f] != save["form_before"][f]]
        plan.append({**{k: v for k, v in save.items() if k != "form_before"},
                     "form_fields_changed": changed, "form_before": save["form_before"], "form_after": form_after})
    plan.sort(key=lambda p: min(p["rows"]))
    PLAN.write_text(json.dumps({"snapshot": "2026-12-15", "host": HOST, "saves": plan}, ensure_ascii=False, indent=1))

    counts = Counter((r["field"], r["action"]) for r in out_rows)
    write_report(out_rows, plan, counts)
    print(f"{len(out_rows)} rows from the sheet")
    for (field, action), n in sorted(counts.items()):
        print(f"  {field:12} {action:8} {n}")
    both = sum(1 for p in plan if len(p["changes"]) == 2)
    no_org = sum(1 for p in plan if p["organisation"] in ("", "-"))
    not_ready = [p for p in plan if p["republish_blockers"]]
    print(f"{len(plan)} saves (one per dataset; {both} change both title and geography)")
    print(f"  form fields changed: {Counter(f for p in plan for f in p['form_fields_changed'])}")
    print(f"  no organisation: {no_org}; would fail DataSpace's publish check if unpublished: {len(not_ready)} "
          f"{Counter(b for p in not_ready for b in p['republish_blockers'])}")
    print(f"  warnings on {sum(1 for r in out_rows if r['warnings'] and r['action'] == 'apply')} rows to apply")
    print(f"-> {PLAN}\n-> {REPORT}")


def write_report(rows: list[dict], plan: list[dict], counts: Counter) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head_font, head_fill = Font(name="Arial", bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")

    def sheet(wb: Workbook, title: str, header: list[str], widths: list[int], data: list[list]) -> None:
        ws = wb.create_sheet(title)
        ws.append(header)
        for row in data:
            ws.append(row)
        for col, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(col)].width = width
        for cell in ws[1]:
            cell.font, cell.fill = head_font, head_fill
        for line in ws.iter_rows(min_row=2):
            for cell in line:
                cell.font = Font(name="Arial")
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.number_format = "@"
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}{len(data) + 1}"

    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Summary", ["Field", "Action", "Rows"], [14, 12, 8],
          [[f, a, n] for (f, a), n in sorted(counts.items())]
          + [["", "", ""], ["Saves", "one per dataset", len(plan)]])
    sheet(wb, "Rows", ["Sheet row", "Dataset", "Field", "Before (sheet)", "Now (2026-12-15 snapshot)", "After",
                       "Action", "Reason", "Warnings", "Dataset id"],
          [9, 40, 11, 40, 40, 40, 9, 36, 40, 38],
          [[r["row"], r["dataset"], r["field"], r["before"], r["snapshot_value"], r["after"], r["action"],
            r["reason"], r["warnings"], r["dataset_id"]] for r in rows])
    sheet(wb, "Saves", ["Sheet rows", "Dataset id", "Organisation", "Title now", "Title after", "Geography now",
                        "Geography after", "Form fields changed", "Would fail republish (GraphQL route)", "Admin link"],
          [10, 38, 22, 40, 40, 30, 30, 18, 24, 60],
          [[", ".join(map(str, p["rows"])), p["dataset_id"], p["organisation"], p["title"],
            p["changes"].get("title", {}).get("to", ""),
            p["changes"].get("geographies", {}).get("from_names", ""),
            p["changes"].get("geographies", {}).get("to_names", ""),
            ", ".join(p["form_fields_changed"]), ", ".join(p["republish_blockers"]), p["admin_url"]] for p in plan])
    wb.save(REPORT)


if __name__ == "__main__":
    main()
