"""Evidence for the title-vs-description review: the published datasets the "Before & After" tab has no Title row for.

Reads the tab (a get_values JSON saved under out/sheet-<day>/), today's published list (out/sheet-<day>/
published_list.json), the 2026-12-18 dump and its file summaries, and the applied fixes. Writes
out/sheet-<day>/review/titles_batch_NN.json: for each dataset its title today, its description as plain text,
tags, geography, organisation, and each file's name, columns and first rows (contact columns left out).

    python build_title_review.py [--day 2026-12-21] [--size 20]
"""

from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
DUMP_DAY = "2026-12-18"
PRIVATE = re.compile(r"contact|e-?mail|phone|mobile", re.I)


def plain(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\xa0", " ").split())


def file_evidence(resource: dict, summary: dict | None) -> dict:
    entry: dict = {"name": resource["name"], "format": resource["file"].get("format", "")}
    if not summary or summary.get("skipped") or summary.get("error"):
        entry["read"] = "not read"
        return entry
    columns = summary.get("columns", [])
    keep = [i for i, c in enumerate(columns) if not PRIVATE.search(str(c))]
    if columns:
        entry["columns"] = [columns[i] for i in keep][:30]
        entry["rows"] = summary.get("rows")
        entry["sample"] = [[str(row[i])[:300] for i in keep if i < len(row)] for row in summary.get("sample", [])[:3]
                           if any(str(c).strip() for c in row)]
    for key in ("top_level", "first_text", "members"):
        if key in summary:
            entry[key] = summary[key][:600] if isinstance(summary[key], str) else summary[key][:20]
    if "sheets" in summary:
        entry["sheets"] = {name: [c for c in s.get("columns", []) if not PRIVATE.search(str(c))][:20]
                           for name, s in list(summary["sheets"].items())[:3]}
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-21")
    parser.add_argument("--size", type=int, default=20)
    args = parser.parse_args()
    base = OUT / f"sheet-{args.day}"
    tab = json.loads((base / "before_after_values.json").read_text())["values"]
    with_title = set()
    for row in tab[1:]:
        m = re.search(r"datasets/([0-9a-f-]{36})", row[9] if len(row) > 9 else "")
        if m and row[2] == "Title":
            with_title.add(m.group(1))
    published = {r["id"]: r for r in json.loads((base / "published_list.json").read_text())}
    dump = {d["id"]: d for d in json.loads((OUT / f"dump-{DUMP_DAY}" / "dump.json").read_text())["datasets"]}
    summaries = json.loads((OUT / f"dump-{DUMP_DAY}" / "files_summary.json").read_text())
    plan = {e["dataset_id"]: e for e in json.loads((OUT / "fix_changes.json").read_text())["datasets"]}
    applied = {json.loads(line)["dataset_id"] for line in (OUT / "fix_log.jsonl").read_text().splitlines()
               if json.loads(line).get("action") == "applied"}

    packets = []
    for did, now in sorted(published.items(), key=lambda kv: kv[1]["title"].casefold()):
        if did in with_title:
            continue
        d = dump[did]
        description = plan[did]["after"]["description"] if did in applied else d["description"]
        packets.append({
            "dataset_id": did,
            "title": now["title"],
            "description": plain(description),
            "tags": [t["name"].strip() for t in d["tags"]],
            "geographies": [g["name"] for g in d["geographies"]],
            "organization": now["organization"],
            "files": [file_evidence(r, summaries.get(r["id"])) for r in d["resources"][:6]],
            "more_files": max(0, len(d["resources"]) - 6),
        })
    out = base / "review"
    out.mkdir(parents=True, exist_ok=True)
    for n in range(0, len(packets), args.size):
        (out / f"titles_batch_{n // args.size + 1:02}.json").write_text(
            json.dumps(packets[n:n + args.size], ensure_ascii=False, indent=1))
    print(f"{len(packets)} datasets without a Title row -> {out}")


if __name__ == "__main__":
    main()
