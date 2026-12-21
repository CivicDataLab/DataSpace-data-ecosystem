"""Plan the 2026-12-21 title changes ("To apply" rows of the title vs description review), offline.

Each entry has the same shape as out/fix_changes.json (build_fix_changes.py), so apply_fixes.py can send it:
    python apply_fixes.py --plan out/fix_changes_2026-12-21.json --ids 2e97e3e2        # read only
    python apply_fixes.py --plan out/fix_changes_2026-12-21.json --ids 2e97e3e2 --go   # send
"Before" is the dataset as the 2026-12-18 dump read it; apply_fixes.py refuses to send if the platform no longer
holds exactly that. Only the title changes. Sends nothing anywhere.

    python build_title_fixes.py
"""

from __future__ import annotations

import json
from pathlib import Path

import check_titles
import plan_fixes
import title_review_rows
from build_fix_changes import form_of, record

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
DUMP = OUT / "dump-2026-12-18"
DAY = "2026-12-21"
FIRST_NEW_ROW = 301  # new_rows.json was written to the tab from row 301 down
# Geography rows where the user wrote the new title in the After column on 2026-12-21
SHEET_EDITS = {"2e97e3e2": 293, "44669ce4": 296}


def main() -> None:
    dump = json.loads((DUMP / "dump.json").read_text())
    published = {d["id"]: d for d in dump["datasets"] if d["status"] == "PUBLISHED"}
    rows = json.loads((OUT / f"sheet-{DAY}" / "new_rows.json").read_text())["rows"]
    links = {r[9].rsplit("/", 1)[1]: FIRST_NEW_ROW + i for i, r in enumerate(rows)}

    entries, problems = [], []
    for prefix, decision in title_review_rows.DECISIONS.items():
        if decision.get("status") != "To apply":
            continue
        found = [i for i in published if i.startswith(prefix)]
        if len(found) != 1:
            raise SystemExit(f"{prefix}: matches {len(found)} published datasets")
        did = found[0]
        d = published[did]
        form = plan_fixes.parse_form((DUMP / "raw" / "datasets" / f"{did}.html").read_text())
        if form is None:
            raise SystemExit(f"{did}: form not read from the dump")
        before = record(d, form)
        if form_of(before) != form:
            problems.append(f"{did}: the record does not rebuild the form")
        after = json.loads(json.dumps(before))
        after["title"] = decision["title"]
        row = links[did]
        if rows[row - FIRST_NEW_ROW][4] != decision["title"]:
            problems.append(f"{did}: sheet row {row} After is not {decision['title']!r}")
        sheet_rows = sorted({row, *([SHEET_EDITS[prefix]] if prefix in SHEET_EDITS else [])})
        warnings = []
        flags = check_titles.check(after["title"])
        if "too_long" in flags:
            warnings.append(f"title {flags['too_long']}, over the data team's 60")
        entry = {
            "dataset_id": did,
            "admin_url": d["admin_url"],
            "sheet_rows": sheet_rows,
            "changed_fields": ["title"],
            "hold": None,
            "warnings": warnings,
            "changes": {"title": {"before": before["title"], "after": after["title"]}},
            "sources": [{"field": "title", "source": f"sheet, {DAY}: {decision['found']}", "rows": sheet_rows,
                         "value": after["title"]}],
            "proposals_not_applied": [],
            "before": before,
            "after": after,
            "form_after": form_of(after),
        }
        diff = sorted(k for k in entry["form_after"] if entry["form_after"][k] != form[k])
        if diff != ["title"]:
            problems.append(f"{did}: form differs in {diff}, not only the title")
        entries.append(entry)

    # no new title may equal another published dataset's title
    final = {did: d["title"] for did, d in published.items()}
    for e in entries:
        final[e["dataset_id"]] = e["after"]["title"]
    for e in entries:
        twins = [x for x, t in final.items()
                 if x != e["dataset_id"] and check_titles.norm(t) == check_titles.norm(e["after"]["title"])]
        if twins:
            e["hold"] = f"same title as {', '.join(twins)}; decide before sending"

    if problems:
        raise SystemExit("\n".join(problems))
    path = OUT / f"fix_changes_{DAY}.json"
    path.write_text(json.dumps({"made": DAY, "from": str(DUMP.relative_to(HERE)), "datasets": entries},
                               ensure_ascii=False, indent=1))
    for e in entries:
        print(f"{e['dataset_id'][:8]}  rows {e['sheet_rows']}  {e['changes']['title']['before']!r} -> "
              f"{e['changes']['title']['after']!r}  hold={e['hold']}  warnings={e['warnings']}")
    print(f"wrote {path.relative_to(HERE)}")


if __name__ == "__main__":
    main()
