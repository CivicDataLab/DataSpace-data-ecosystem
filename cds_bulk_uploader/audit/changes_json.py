"""Before/after of every planned fix, one entry per dataset, with the dataset's complete metadata (offline).

Run after plan_fixes.py. Reads out/fix_plan.json, out/before_after.json, the 2026-12-15 snapshot
(out/metadata.json) and the cached admin pages (out/raw/datasets/<id>.html, out/raw/metadata/<id>.html).
Writes out/fix_changes.json. Sends nothing anywhere.

Each record is the whole dataset as the admin shows it: title, description, slug, status, organisation,
dataset type, access type, licence, tags, sectors, geographies and every metadata item (Source Website,
Date of Creation, Source identifier). "after" is "before" with only the sheet's changes applied, so
it can be sent whole: DataSpace replaces tags, sectors, geographies and metadata items as a set.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import check_titles
import plan_fixes

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
PLAN = OUT / "fix_plan.json"
ROWS = OUT / "before_after.json"
SNAPSHOT = OUT / "metadata.json"
RAW = OUT / "raw"
RESULT = OUT / "fix_changes.json"
REFERENCE = HERE.parent / "dataspace" / "reference.json"  # dev's lists: its ids match DataKeep's (see notes)


def selected(page: str, name: str) -> list[dict[str, str]]:
    """The chosen options of one <select>: [{id, name}]."""
    form = re.search(r'<form[^>]*id="dataset_form"[\s\S]*?</form>', page).group(0)
    block = re.search(rf'<select[^>]*name="{name}"[^>]*>([\s\S]*?)</select>', form).group(1)
    return [{"id": html.unescape(v), "name": html.unescape(t)}
            for v, t in re.findall(r'<option value="([^"]*)"[^>]*\bselected\b[^>]*>([^<]*)', block) if v]


def metadata_items(dataset_id: str, items_by_label: dict[str, dict]) -> list[dict]:
    """Every metadata item of a dataset from its cached admin list (row id, item, type, value)."""
    page = (RAW / "metadata" / f"{dataset_id}.html").read_text()
    rows = re.findall(
        r'name="_selected_action" value="(\d+)"[\s\S]*?<td class="field-metadata_item[^"]*">([\s\S]*?)</td>'
        r'<td class="field-value">([\s\S]*?)</td></tr>', page)
    count = re.search(r"(\d+) dataset metadatas?", page)
    if not count or int(count.group(1)) != len(rows):
        raise SystemExit(f"{dataset_id}: read {len(rows)} metadata rows, the admin says {count and count.group(1)}")
    items = []
    for row_id, label, value in rows:
        match = re.fullmatch(r"(.*) \(([A-Z_]+)\)", html.unescape(label).strip())
        name, kind = (match.group(1), match.group(2)) if match else (html.unescape(label).strip(), "")
        ref = items_by_label.get(name)
        items.append({"item": name, "data_type": kind, "item_id": ref["id"] if ref else None,
                      "value": html.unescape(value), "admin_row_id": row_id})
    return sorted(items, key=lambda i: i["item"])


def sector_names() -> dict[str, str]:
    """Sector id -> name from the cached sector list (the dataset form labels them "Sector object (id)")."""
    page = (RAW / "sectors.html").read_text()
    return {i: html.unescape(n) for i, n in re.findall(r'href="/admin/api/sector/([^/]+)/change/"[^>]*>([^<]*)<', page)}


def record(dataset_id: str, form: dict, page: str, snapshot: dict, geos: dict,
           items_by_label: dict[str, dict], sectors: dict[str, str]) -> dict:
    org = selected(page, "organization")
    licence = selected(page, "license")
    return {
        "title": form["title"],
        "description": form["description"],
        "slug": form["slug"],
        "status": form["status"],
        "organization": org[0] if org else None,
        "dataset_type": form["dataset_type"],
        "access_type": form["access_type"],
        "license": {"value": licence[0]["id"], "label": licence[0]["name"]} if licence else None,
        "tags": selected(page, "tags"),
        "sectors": [{"id": s["id"], "name": sectors[s["id"]]} for s in selected(page, "sectors")],
        "geographies": [{"id": g, "name": geos[g]["name"], "type": geos[g]["type"]}
                        for g in sorted(form["geographies"], key=int)],
        "metadata": metadata_items(dataset_id, items_by_label),
        "user_id": form["user"] or None,
        "dataspace_id": form["dataspace"] or None,
        "files": len(snapshot["resources"]),
    }


def main() -> None:
    plan = json.loads(PLAN.read_text())["saves"]
    sheet = {r["row"]: r for r in json.loads(ROWS.read_text())["rows"]}
    snap = json.loads(SNAPSHOT.read_text())
    datasets = {d["id"]: d for d in snap["datasets"]}
    geos = snap["geographies"]
    reference = json.loads(REFERENCE.read_text())
    items_by_label = {m["label"]: m for m in reference["metadata_items"]}
    sectors = sector_names()

    final = {did: d["title"] for did, d in datasets.items()}
    for save in plan:
        if "title" in save["changes"]:
            final[save["dataset_id"]] = save["changes"]["title"]["to"]
    by_title: dict[str, list[str]] = defaultdict(list)
    for did, title in final.items():
        by_title[check_titles.norm(title)].append(did)

    entries = []
    for save in plan:
        did = save["dataset_id"]
        page = (RAW / "datasets" / f"{did}.html").read_text()
        form = plan_fixes.parse_form(page)
        if form != save["form_before"]:
            raise SystemExit(f"{did}: cached form differs from fix_plan.json; run plan_fixes.py again")
        before = record(did, form, page, datasets[did], geos, items_by_label, sectors)
        if before["title"] != datasets[did]["title"] or [g["id"] for g in before["geographies"]] != sorted(
                datasets[did]["geographies"], key=int):
            raise SystemExit(f"{did}: cached page and snapshot disagree")
        after = json.loads(json.dumps(before))
        changes = {}
        if "title" in save["changes"]:
            after["title"] = save["changes"]["title"]["to"]
            changes["title"] = {"before": before["title"], "after": after["title"]}
        if "geographies" in save["changes"]:
            ids = save["changes"]["geographies"]["to"]
            after["geographies"] = [{"id": g, "name": geos[g]["name"], "type": geos[g]["type"]} for g in ids]
            changes["geographies"] = {"before": [g["name"] for g in before["geographies"]],
                                      "after": [g["name"] for g in after["geographies"]]}
        unchanged = [k for k in before if before[k] == after[k]]
        if sorted(set(before) - set(unchanged)) != sorted(changes):
            raise SystemExit(f"{did}: more changed than planned")

        warnings, hold = [], None
        if "title" in changes:
            flags = check_titles.check(after["title"])
            if "too_long" in flags:
                warnings.append(f"title {flags['too_long']}, over the data team's 60")
            twins = [x for x in by_title[check_titles.norm(after["title"])] if x != did]
            if twins:
                hold = f"after the change, same title as {', '.join(twins)}; decide before sending"
        entries.append({
            "dataset_id": did,
            "admin_url": save["admin_url"],
            "sheet_rows": save["rows"],
            "what_changed": [f"{sheet[n]['field']}: {sheet[n]['what_changed']}" for n in save["rows"]],
            "changed_fields": sorted(changes),
            "hold": hold,
            "warnings": warnings,
            "changes": changes,
            "before": before,
            "after": after,
        })

    planned = {n for e in entries for n in e["sheet_rows"]}
    not_changed = [{"row": r["row"], "dataset_id": r.get("dataset_id", ""), "dataset": r["dataset"],
                    "field": r["field"], "reason": r["what_changed"]}
                   for r in sheet.values() if r["row"] not in planned]
    result = {
        "made": date.today().isoformat(),
        "host": f"https://{plan_fixes.HOST}",
        "snapshot": "2026-12-15, read-only from the DataKeep admin; re-read each dataset before sending",
        "notes": [
            "before = the dataset as the snapshot holds it; after = the same with only the sheet's changes.",
            "Send 'after' whole: DataSpace replaces tags, sectors, geographies and metadata items as a set, "
            "and resets licence and access type when left out.",
            "tags are {id, name}: the admin form takes ids, GraphQL updateDataset takes names. Names are exact, "
            "trailing spaces included (e.g. 'Text-Corpus '): send them as they are, or a different tag may be used.",
            "metadata item_id is dev's id (dataspace/reference.json). DataKeep's 8 sectors and 233 places have "
            "the same ids as dev's, so these are likely right; confirm on DataKeep before sending.",
            "admin_row_id is the DatasetMetadata row in the DataKeep admin, for reference.",
            "status is PUBLISHED for all; DataSpace's API edits only drafts.",
        ],
        "counts": {
            "datasets": len(entries),
            "changed_fields": dict(Counter(f for e in entries for f in e["changed_fields"])),
            "held": sum(1 for e in entries if e["hold"]),
            "with_warnings": sum(1 for e in entries if e["warnings"]),
            "sheet_rows_changed": len(planned),
            "sheet_rows_not_changed": len(not_changed),
        },
        "metadata_items": [{"item": m["label"], "data_type": m["data_type"], "item_id_on_dev": m["id"]}
                           for m in reference["metadata_items"]],
        "datasets": entries,
        "not_changed": sorted(not_changed, key=lambda r: r["row"]),
    }
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(result["counts"], indent=1))
    print(f"metadata items: {Counter(i['item'] for e in entries for i in e['before']['metadata'])}")
    print(f"-> {RESULT}")


if __name__ == "__main__":
    main()
