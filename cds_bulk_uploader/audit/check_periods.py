"""Check the time-period review's answers against the files and the title rules (offline).

Reads out/dump-<day>/review/batch_NN.json and result_NN.json, files_summary.json and dump.json.
Writes out/dump-<day>/review/periods_checked.json: one entry per published dataset with the review's answer
and every problem found, and prints a summary.

    python check_periods.py [--day 2026-12-18]
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent

PERIOD = re.compile(
    r"^(?:"
    r"\d{4}"                                  # 2020
    r"|\d{4}-\d{4}"                           # 2018-2022
    r"|\d{4}-\d{2}"                           # 2022-23
    r"|\d{4}-\d{2} to \d{4}-\d{2}"            # 2018-19 to 2022-23
    r"|(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{4}"
    r")$"
)
YEAR = re.compile(r"(?<!\d)(1[89]\d{2}|20[0-3]\d)(?!\d)")
FISCAL = re.compile(r"(?<!\d)((?:19|20)\d{2})[-–/](\d{2})(?!\d)")
DASHES = "–—"


def years_in(text: str) -> set[int]:
    """Calendar years in text, plus the second year of a financial year (2022-23 gives 2022 and 2023)."""
    found = {int(y) for y in YEAR.findall(text)}
    for start, end in FISCAL.findall(text):
        nxt = int(start[:2] + end)
        if nxt == int(start) + 1:
            found.add(nxt)
    return found


def period_years(period: str) -> tuple[int, int] | None:
    ys = sorted(years_in(period))
    if not ys:
        return None
    return ys[0], ys[-1]


def file_years(summary: dict) -> set[int]:
    """Years in a file's own content: date and year columns, year headers, text above tables, PDF text."""
    found: set[int] = set()
    parts = [summary]
    parts += list((summary.get("sheets") or {}).values())
    for p in parts:
        for first, last, *_ in (p.get("column_years") or {}).values():
            found |= years_in(str(first)) | years_in(str(last))
        for y in p.get("header_years") or []:
            found |= years_in(str(y))
        for y in p.get("text_years") or []:
            found |= years_in(str(y))
        found |= years_in(" ".join(str(x) for x in (p.get("above_header") or [])))
    found |= years_in(" ".join(summary.get("members") or []))
    return found


def column_spans(summary: dict) -> list[tuple[int, int]]:
    """(first, last) year of each date or year column: the strongest evidence of a span."""
    spans = []
    for p in [summary, *(summary.get("sheets") or {}).values()]:
        for first, last, *_ in (p.get("column_years") or {}).values():
            a, b = years_in(str(first)), years_in(str(last))
            if a and b:
                spans.append((min(a), max(b)))
    return spans


def title_change(planned: str, after: str, period: str) -> str:
    if after == planned:
        return "same"
    if planned.translate(str.maketrans({c: "-" for c in DASHES})) == after:
        return "dash only"
    if after == f"{planned} ({period})":
        return "appended"
    strip = re.compile(r"[\s,]*\(?[^()]*\d{4}[^()]*\)?\s*$")
    if strip.sub("", planned).rstrip() == strip.sub("", after).rstrip():
        return "period replaced"
    return "other"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-18")
    args = parser.parse_args()
    base = HERE / "out" / f"dump-{args.day}"
    review = base / "review"
    summaries = json.loads((base / "files_summary.json").read_text())
    dump = {d["id"]: d for d in json.loads((base / "dump.json").read_text())["datasets"]}
    by_dataset: dict[str, list[dict]] = {}
    for s in summaries.values():
        by_dataset.setdefault(s["dataset_id"], []).append(s)

    checked = []
    for batch_path in sorted(review.glob("batch_*.json")):
        batch = json.loads(batch_path.read_text())
        result_path = review / batch_path.name.replace("batch_", "result_")
        results = {r["dataset_id"]: r for r in json.loads(result_path.read_text())}
        extra = set(results) - {p["dataset_id"] for p in batch}
        if extra:
            print(f"{result_path.name}: answers for datasets not in the batch: {sorted(extra)}")
        for packet in batch:
            did = packet["dataset_id"]
            r = results.get(did)
            entry = {"dataset_id": did, "batch": batch_path.stem, "title_now": packet["title_now"],
                     "title_planned": packet["title_planned"], "problems": []}
            checked.append(entry)
            if r is None:
                entry["problems"].append("no answer")
                continue
            entry.update({k: r.get(k) for k in ("has_period", "period", "confidence", "title_after", "evidence",
                                                 "note")})
            probs = entry["problems"]
            planned, after, period = packet["title_planned"], r.get("title_after", ""), r.get("period") or ""
            if r.get("title_planned") != planned:
                probs.append("answer's title_planned differs from the batch")
            change = title_change(planned, after, period)
            entry["change"] = change
            if bool(r.get("title_changed")) != (after != planned):
                probs.append("title_changed flag wrong")
            if change == "other":
                probs.append("title reworded beyond the period")
            if change == "dash only":
                probs.append("only the dash changed")
            if r.get("has_period"):
                if not PERIOD.match(period):
                    probs.append(f"period wording not in the list: {period!r}")
                span = period_years(period)
                if span is None:
                    probs.append("period has no year")
                elif not (years_in(after) & set(range(span[0], span[1] + 1))) and not re.search(
                        re.escape(period), after):
                    probs.append("title does not state the period")
                # evidence: years from the files, file names and description
                d = dump.get(did, {})
                fy: set[int] = set()
                spans: list[tuple[int, int]] = []
                for s in by_dataset.get(did, []):
                    fy |= file_years(s)
                    spans += column_spans(s)
                names = " ".join(res["name"] for res in d.get("resources", []))
                desc = html.unescape(re.sub(r"<[^>]+>", " ", d.get("description", "")))
                ny, dy, ty = years_in(names), years_in(desc), years_in(packet["title_now"] + " " + planned)
                name_years = sorted(ny)
                if span and name_years and packet.get("more_files"):
                    if name_years[0] < span[0] - 1 or name_years[-1] > span[1] + 1:
                        probs.append(f"file names span {name_years[0]}-{name_years[-1]} beyond the period "
                                     f"(packet showed 8 of {8 + packet['more_files']} files)")
                if span:
                    ends = set(span)
                    where = [n for n, ys in (("files", fy), ("file names", ny), ("description", dy),
                                             ("title", ty)) if ends <= ys]
                    entry["period_found_in"] = where
                    if not where:
                        loose = fy | ny | dy | ty
                        if ends <= loose:
                            entry["period_found_in"] = ["combined sources"]
                        else:
                            probs.append(f"period ends {sorted(ends - loose)} not found in files, names, "
                                         f"description or title")
                    if spans:
                        lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
                        entry["file_column_span"] = [lo, hi]
                        if span[0] > lo + 1 or span[1] < hi - 1:
                            probs.append(f"files' date columns span {lo}-{hi}, wider than the period")
                        if span[0] < lo - 1 or span[1] > hi + 1:
                            probs.append(f"period wider than the files' date columns ({lo}-{hi})")
            else:
                if after != planned:
                    probs.append("title changed although no period")
                if years_in(planned):
                    entry["note_years_in_title"] = sorted(years_in(planned))
            if any(c in after for c in DASHES) and after != planned:
                probs.append("en or em dash in a changed title")
            if len(after) > 60:
                entry["over_60"] = len(after)

    out = review / "periods_checked.json"
    out.write_text(json.dumps(checked, ensure_ascii=False, indent=1))
    changes: dict[str, int] = {}
    for e in checked:
        changes[e.get("change", "?")] = changes.get(e.get("change", "?"), 0) + 1
    print(f"{len(checked)} datasets; has period {sum(1 for e in checked if e.get('has_period'))}; "
          f"title changes {changes}")
    print(f"with problems: {sum(1 for e in checked if e['problems'])}; "
          f"confidence low {sum(1 for e in checked if e.get('confidence') == 'low')}")
    tally: dict[str, int] = {}
    for e in checked:
        for p in e["problems"]:
            key = re.sub(r"[:(].*", "", p).strip()
            tally[key] = tally.get(key, 0) + 1
    for k, v in sorted(tally.items(), key=lambda kv: -kv[1]):
        print(f"  {v:3}  {k}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
