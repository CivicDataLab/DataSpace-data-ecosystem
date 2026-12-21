"""Is anything missing from the before/after list? Offline checks on out/fix_changes.json.

1. The admin form: every cached change form has the same fields, and each save's form can be rebuilt from the
   JSON's "after" record alone (it equals fix_plan.json's form_after).
2. The audit, again: apply every "after" to the 2026-12-15 snapshot (all published datasets) and re-run the title
   and metadata checks. Each rule problem is then fixed, still open (and whether the sheet has a row for it), or
   new (made by a change).

Writes out/after_check.json. Sends nothing anywhere.
"""

from __future__ import annotations

import copy
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import check_metadata
import check_titles
import plan_fixes

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
RESULT = OUT / "after_check.json"
EXPECTED_NAMES = set(plan_fixes.FORM_FIELDS) | {"csrfmiddlewaretoken", "_save", "_continue", "_addanother"}
# Which sheet field covers which check.
SHEET_FIELD = {"placeholder": "Title", "duplicate": "Title", "too_long": "Title", "full_stop": "Title",
               "forbidden_chars": "Title", "spacing": "Title", "geo_missing": "Geography",
               "geo_too_broad": "Geography", "geo_all_states": "Geography", "geo_mismatch": "Geography",
               "description": "Description"}


def form_from_record(r: dict) -> dict:
    """The admin change form a browser would send for a record of fix_changes.json."""
    return {
        "title": r["title"], "description": r["description"], "slug": r["slug"],
        "organization": r["organization"]["id"] if r["organization"] else "",
        "user": r["user_id"] or "", "dataspace": r["dataspace_id"] or "",
        "tags": [t["id"] for t in r["tags"]], "status": r["status"],
        "sectors": [s["id"] for s in r["sectors"]], "geographies": [g["id"] for g in r["geographies"]],
        "access_type": r["access_type"], "license": r["license"]["value"] if r["license"] else "",
        "dataset_type": r["dataset_type"],
    }


def same_form(a: dict, b: dict) -> bool:
    return all((sorted(a[k]) == sorted(b[k])) if k in plan_fixes.MULTI else a[k] == b[k] for k in plan_fixes.FORM_FIELDS)


def rule_problems(datasets: list[dict], geographies: dict) -> dict[str, dict[str, str]]:
    """dataset id -> {check: detail} for the rule checks of check_titles and check_metadata."""
    places = check_metadata.Places(geographies)
    today = date.today()
    groups: dict[str, list[dict]] = defaultdict(list)
    for d in datasets:
        groups[check_titles.norm(d["title"])].append(d)
    found: dict[str, dict[str, str]] = {}
    for d in datasets:
        f = {k: v for k, v in check_titles.check(d["title"]).items() if check_titles.CHECKS[k][0] == "rule"}
        twins = [x for x in groups[check_titles.norm(d["title"])] if x is not d]
        if twins:
            f["duplicate"] = ", ".join(x["id"] for x in twins)
        meta = {**check_metadata.check_geography(d, places), **check_metadata.check_other(d, today)}
        f.update({k: v for k, v in meta.items() if check_metadata.CHECKS[k][0] == "rule"})
        found[d["id"]] = f
    return found


def main() -> None:
    changes = json.loads((OUT / "fix_changes.json").read_text())
    plan = {p["dataset_id"]: p for p in json.loads((OUT / "fix_plan.json").read_text())["saves"]}
    sheet = json.loads((OUT / "before_after.json").read_text())["rows"]
    snap = json.loads((OUT / "metadata.json").read_text())

    # 1. The admin form.
    name_sets = Counter()
    for e in changes["datasets"]:
        page = (OUT / "raw" / "datasets" / f"{e['dataset_id']}.html").read_text()
        form = re.search(r'<form[^>]*id="dataset_form"[\s\S]*?</form>', page).group(0)
        name_sets[frozenset(re.findall(r'<(?:input|select|textarea)\b[^>]*\bname="([^"]*)"', form))] += 1
    unexpected = {n for s in name_sets for n in s} - EXPECTED_NAMES
    missing = EXPECTED_NAMES - set.intersection(*(set(s) for s in name_sets))
    rebuilt_before = sum(same_form(form_from_record(e["before"]), plan[e["dataset_id"]]["form_before"])
                         for e in changes["datasets"])
    rebuilt_after = sum(same_form(form_from_record(e["after"]), plan[e["dataset_id"]]["form_after"])
                        for e in changes["datasets"])
    form_check = {"datasets": len(changes["datasets"]), "distinct_field_sets": len(name_sets),
                  "unexpected_fields": sorted(unexpected), "missing_fields": sorted(missing),
                  "before_rebuilt_from_json": rebuilt_before, "after_rebuilt_from_json": rebuilt_after}

    # 2. The audit, before and after the changes.
    before_sets = snap["datasets"]
    after_sets = copy.deepcopy(before_sets)
    by_id = {d["id"]: d for d in after_sets}
    for e in changes["datasets"]:
        d = by_id[e["dataset_id"]]
        d["title"] = e["after"]["title"]
        d["geographies"] = [g["id"] for g in e["after"]["geographies"]]
    was = rule_problems(before_sets, snap["geographies"])
    now = rule_problems(after_sets, snap["geographies"])
    sheet_rows = defaultdict(list)
    for r in sheet:
        sheet_rows[(r["dataset_id"], r["field"])].append(r)
    titles = {d["id"]: d["title"] for d in after_sets}

    fixed, still_open, new = Counter(), [], []
    for did in was:
        for check in was[did]:
            if check not in now[did]:
                fixed[check] += 1
        for check, detail in now[did].items():
            field = SHEET_FIELD.get(check)
            rows = sheet_rows.get((did, field), []) if field else []
            item = {"dataset_id": did, "title": titles[did], "check": check,
                    "kind": (check_titles.CHECKS.get(check) or check_metadata.CHECKS[check])[1], "detail": detail,
                    "sheet_field": field or "(not in the sheet: no column for it)",
                    "sheet_row": rows[0]["row"] if rows else None,
                    "sheet_says": rows[0]["what_changed"] if rows else ""}
            (still_open if check in was[did] else new).append(item)

    after_of = {r["row"]: r["after"].strip() for r in sheet}
    for i in still_open + new:
        if i["sheet_field"].startswith("("):
            i["status"] = "no sheet column"
        elif not i["sheet_row"]:
            i["status"] = "MISSING: no sheet row"
        elif after_of[i["sheet_row"]]:
            i["status"] = "sheet After applied, still flagged"
        else:
            i["status"] = "sheet row, no After"

    def tally(items: list[dict]) -> dict:
        return dict(sorted(Counter(f"{i['check']} / {i['status']}" for i in items).items()))

    result = {"made": date.today().isoformat(), "form": form_check,
              "rule_problems": {"before": sum(len(v) for v in was.values()),
                                "after": sum(len(v) for v in now.values())},
              "fixed": dict(fixed), "new": new, "new_summary": tally(new),
              "still_open_summary": tally(still_open), "still_open": still_open}
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in result.items() if k not in ("new", "still_open")}, indent=1))
    print(f"-> {RESULT}")


if __name__ == "__main__":
    main()
