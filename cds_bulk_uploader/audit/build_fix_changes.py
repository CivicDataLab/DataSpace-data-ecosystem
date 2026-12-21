"""Before/after of every planned fix, one entry per dataset, from the 2026-12-18 dump (offline).

Brings together:
  - the sheet's "Before & after" rows (out/fix_plan.json, made by plan_fixes.py; checked against 2026-12-18);
  - titles and descriptions written for the rows with a blank After (extra_fixes.json);
  - the time-period review (out/dump-<day>/review/periods_checked.json) and the decisions on it
    (period_decisions.json).
Each record is the whole dataset as the admin form holds it, plus its metadata items, so "after" can be sent
whole. Every change says where it came from. Writes out/fix_changes.json (the 2026-12-15 version is kept as
out/fix_changes_2026-12-15.json). Sends nothing anywhere.

    python build_fix_changes.py [--day 2026-12-18]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import check_titles
import plan_fixes

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"


def by_prefix(entries: dict, ids: set[str], what: str) -> dict[str, dict]:
    """Resolve id prefixes to full published dataset ids; each prefix must name exactly one."""
    resolved = {}
    for prefix, value in entries.items():
        found = [i for i in ids if i.startswith(prefix)]
        if len(found) != 1:
            raise SystemExit(f"{what}: prefix {prefix} matches {len(found)} published datasets")
        resolved[found[0]] = value
    return resolved


def as_html_like(current: str, text: str) -> str:
    """Keep the dataset's description format: wrap in <p> when the current one is HTML."""
    return f"<p>{text}</p>" if current.lstrip().startswith("<") else text


def record(d: dict, form: dict) -> dict:
    """The dataset as the form holds it, with names for the ids, and its metadata items."""
    return {
        "title": form["title"],
        "description": form["description"],
        "slug": form["slug"],
        "status": form["status"],
        "organization": d["organization"] if form["organization"] else None,
        "dataset_type": form["dataset_type"],
        "access_type": form["access_type"],
        "license": d["license"] if form["license"] else None,
        "tags": d["tags"],
        "sectors": d["sectors"],
        "geographies": [{"id": g["id"], "name": re.sub(r" \([A-Z_]+\)$", "", g["name"]), "type": g["type"]}
                        for g in d["geographies"]],
        "metadata": d["metadata"],
        "user_id": form["user"] or None,
        "dataspace_id": form["dataspace"] or None,
        "files": len(d["resources"]),
    }


def form_of(rec: dict) -> dict:
    """Rebuild the admin form from a record: the check that the record holds everything the form sends."""
    return {
        "title": rec["title"], "description": rec["description"], "slug": rec["slug"],
        "organization": rec["organization"]["id"] if rec["organization"] else "",
        "user": rec["user_id"] or "", "dataspace": rec["dataspace_id"] or "",
        "tags": [t["id"] for t in rec["tags"]], "status": rec["status"],
        "sectors": [s["id"] for s in rec["sectors"]], "geographies": [g["id"] for g in rec["geographies"]],
        "access_type": rec["access_type"], "license": rec["license"]["value"] if rec["license"] else "",
        "dataset_type": rec["dataset_type"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-18")
    args = parser.parse_args()
    base = OUT / f"dump-{args.day}"
    dump = json.loads((base / "dump.json").read_text())
    datasets = {d["id"]: d for d in dump["datasets"] if d["status"] == "PUBLISHED"}
    geos = dump["reference"]["geographies"]
    ids = set(datasets)
    sheet = {r["row"]: r for r in json.loads((OUT / "before_after.json").read_text())["rows"]}
    plan = {s["dataset_id"]: s for s in json.loads((OUT / "fix_plan.json").read_text())["saves"]}
    review = {e["dataset_id"]: e for e in json.loads((base / "review" / "periods_checked.json").read_text())}
    decisions = by_prefix(json.loads((HERE / "period_decisions.json").read_text())["decisions"], ids,
                          "period_decisions.json")
    extra = by_prefix(json.loads((HERE / "extra_fixes.json").read_text())["fixes"], ids, "extra_fixes.json")
    tiers = json.loads((HERE / "period_decisions.json").read_text())["tiers"]

    entries, problems = [], []
    for did, d in sorted(datasets.items(), key=lambda kv: kv[1]["title"].casefold()):
        page = (base / "raw" / "datasets" / f"{did}.html").read_text()
        form = plan_fixes.parse_form(page)
        if form is None:
            problems.append(f"{did}: form not read")
            continue
        before = record(d, form)
        if form_of(before) != form:
            problems.append(f"{did}: the record does not rebuild the form")
        after = json.loads(json.dumps(before))
        sources: list[dict] = []
        proposals: list[dict] = []
        warnings: list[str] = []
        hold = None
        save = plan.get(did)
        if save and save["form_before"] != form:
            changed = sorted(k for k in form if form[k] != save["form_before"].get(k))
            problems.append(f"{did}: changed on the platform since 2026-12-15 ({', '.join(changed)})")

        # title: the sheet's After, a written title, then the period
        sheet_title = save["changes"]["title"]["to"] if save and "title" in save["changes"] else None
        if sheet_title:
            after["title"] = sheet_title
            sources.append({"field": "title", "source": "sheet",
                            "rows": [n for n in save["rows"] if sheet[n]["field"] == "Title"],
                            "value": sheet_title})
        fix = extra.get(did, {})
        if fix.get("hold"):
            proposals.append({"field": "title" if fix.get("proposal_title") else "description",
                              "value": fix.get("proposal_title"), "why": fix["hold"],
                              "source": f"sheet row {fix['sheet_row']}, not applied"})
        if fix.get("title"):
            after["title"] = fix["title"]
            sources.append({"field": "title", "source": "written 2026-12-18 (blank After)",
                            "rows": [fix["sheet_row"]], "value": fix["title"], "evidence": fix.get("evidence", "")})
        else:
            r = review.get(did, {})
            dec = decisions.get(did)
            planned = after["title"]
            if r and r.get("title_planned") != planned:
                problems.append(f"{did}: review saw planned title {r.get('title_planned')!r}, now {planned!r}")
            tier, new = None, None
            if dec:
                tier = dec["tier"]
                if tier in ("A", "B", "C"):
                    new = dec.get("title") or r.get("title_after")
                elif dec.get("title"):
                    new = dec["title"]
                if dec.get("proposal") or (tier in ("D", "dash", "keep") and r.get("title_after") != planned):
                    proposals.append({"field": "title", "value": dec.get("proposal") or r.get("title_after"),
                                      "why": dec["reason"], "source": f"period review, tier {tier}: {tiers[tier]}"})
            elif r.get("change") == "appended" and r.get("confidence") == "low":
                proposals.append({"field": "title", "value": r["title_after"], "why": r.get("note", ""),
                                  "source": "period review, low confidence: not applied"})
            elif r.get("change") == "appended":
                tier, new = "A", r["title_after"]
            elif r.get("change") not in (None, "same"):
                problems.append(f"{did}: review changed the title ({r.get('change')}) with no decision")
            if new and new != planned:
                after["title"] = new
                sources.append({"field": "title", "source": f"period review 2026-12-18, tier {tier}",
                                "value": new, "period": r.get("period"),
                                "evidence": (dec or {}).get("reason") or "; ".join(
                                    e["detail"] for e in r.get("evidence") or [])[:400],
                                "confidence": r.get("confidence")})
        if fix.get("proposal_title") and not fix.get("hold"):
            proposals.append({"field": "title", "value": fix["proposal_title"],
                              "why": fix.get("warning", "a more precise title"),
                              "source": f"sheet row {fix['sheet_row']}, not applied"})
        if fix.get("warning"):
            warnings.append(fix["warning"])

        # description: written for the rows with a blank After
        if fix.get("description"):
            after["description"] = as_html_like(before["description"], fix["description"])
            sources.append({"field": "description", "source": "written 2026-12-18 (blank After)",
                            "rows": [fix["sheet_row"]], "evidence": fix.get("evidence", "")})

        # geographies: the sheet's
        if save and "geographies" in save["changes"]:
            g = save["changes"]["geographies"]
            if sorted(g["from"], key=int) != sorted(form["geographies"], key=int):
                problems.append(f"{did}: geographies on the platform are not the sheet's Before")
            after["geographies"] = [{"id": i, "name": re.sub(r" \([A-Z_]+\)$", "", geos[i]["name"]),
                                     "type": geos[i]["type"]} for i in g["to"]]
            sources.append({"field": "geographies", "source": "sheet",
                            "rows": [n for n in save["rows"] if sheet[n]["field"] == "Geography"],
                            "value": g["to_names"]})

        changes = {}
        for field in ("title", "description", "geographies"):
            if before[field] != after[field]:
                changes[field] = {"before": before[field], "after": after[field]} if field != "geographies" else {
                    "before": [g["name"] for g in before[field]], "after": [g["name"] for g in after[field]]}
        if [k for k in before if before[k] != after[k] and k not in changes]:
            problems.append(f"{did}: more changed than planned")
        if not changes and not proposals and not warnings:
            continue
        if "title" in changes:
            flags = check_titles.check(after["title"])
            if "too_long" in flags:
                warnings.append(f"title {flags['too_long']}, over the data team's 60")
        entries.append({
            "dataset_id": did,
            "admin_url": d["admin_url"],
            "sheet_rows": sorted({n for s in sources for n in s.get("rows", [])} | set(save["rows"] if save else [])),
            "changed_fields": sorted(changes),
            "hold": hold,
            "warnings": warnings,
            "changes": changes,
            "sources": sources,
            "proposals_not_applied": proposals,
            "before": before,
            "after": after,
            "form_after": form_of(after),
        })

    # the same title on two datasets: hold both
    final = {did: d["title"] for did, d in datasets.items()}
    for e in entries:
        final[e["dataset_id"]] = e["after"]["title"]
    by_title: dict[str, list[str]] = defaultdict(list)
    for did, title in final.items():
        by_title[check_titles.norm(title)].append(did)
    for e in entries:
        twins = [x for x in by_title[check_titles.norm(e["after"]["title"])] if x != e["dataset_id"]]
        if twins and e["changes"]:
            e["hold"] = f"same title as {', '.join(twins)} after the changes; decide before sending"

    for e in entries:  # every after form must rebuild, and differ from before only in the changed fields
        diff = sorted(k for k in e["form_after"] if e["form_after"][k] != form_of(e["before"])[k])
        if diff != sorted(e["changed_fields"]):
            problems.append(f"{e['dataset_id']}: form differs in {diff}, changes say {e['changed_fields']}")

    applied_rows = {n for e in entries if e["changes"] and not e["hold"] for s in e["sources"]
                    for n in s.get("rows", [])}
    not_changed = [{"row": r["row"], "dataset_id": r.get("dataset_id", ""), "dataset": r["dataset"],
                    "field": r["field"], "reason": r["what_changed"]}
                   for r in sheet.values() if r["row"] not in applied_rows]
    sends = [e for e in entries if e["changes"] and not e["hold"]]
    result = {
        "made": date.today().isoformat(),
        "host": f"https://{plan_fixes.HOST}",
        "read": f"{args.day}, read-only from the DataKeep admin; re-read each dataset just before sending",
        "notes": [
            "before = the dataset as the admin showed it on the day read; after = the same with the changes.",
            "form_after is exactly what the admin change form would send (with csrfmiddlewaretoken and _save).",
            "Metadata items (Source Website, Date of Creation...) are separate admin records: a dataset save "
            "leaves them as they are. They are listed for completeness.",
            "Tag names are exact, trailing spaces included (e.g. 'Text-Corpus ').",
            "sources says where each change came from: the sheet (with its rows), a title or description "
            "written on 2026-12-18 for a row with a blank After, or the period review (with its tier).",
            "proposals_not_applied are choices for the user or the data team; nothing in them is in 'after'.",
            "Entries with no changes are listed only for their warnings or proposals.",
        ],
        "period_tiers": tiers,
        "counts": {
            "entries": len(entries),
            "datasets_to_save": len(sends),
            "held": sum(1 for e in entries if e["hold"]),
            "changed_fields": dict(Counter(f for e in sends for f in e["changed_fields"])),
            "title_sources": dict(Counter(s["source"] for e in sends for s in e["sources"] if s["field"] == "title")),
            "titles_over_60": sum(1 for e in sends if any("over the data team's 60" in w for w in e["warnings"])),
            "with_proposals": sum(1 for e in entries if e["proposals_not_applied"]),
            "with_warnings": sum(1 for e in entries if e["warnings"]),
            "sheet_rows_applied": len(applied_rows),
            "sheet_rows_not_applied": len(not_changed),
        },
        "problems": problems,
        "datasets": entries,
        "not_changed": sorted(not_changed, key=lambda r: r["row"]),
    }
    target = OUT / "fix_changes.json"
    keep = OUT / "fix_changes_2026-12-15.json"
    if target.exists() and not keep.exists():
        shutil.copy2(target, keep)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(result["counts"], indent=1, ensure_ascii=False))
    print(f"problems: {len(problems)}")
    for p in problems[:30]:
        print("  ", p)
    print(f"-> {target}")


if __name__ == "__main__":
    main()
