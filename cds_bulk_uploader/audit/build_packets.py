"""Evidence packets for the time-period review: one per published dataset, in batches (offline).

Reads out/dump-<day>/dump.json, files_summary.json (read_files.py) and the sheet rows (out/before_after.json).
Writes out/dump-<day>/review/batch_NN.json: for each dataset its live title, the title the sheet plans, its
description, metadata items, tags, and every file with what read_files.py found (columns, samples, years).

    python build_packets.py [--day 2026-12-18] [--size 26]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def file_evidence(resource: dict, summary: dict | None) -> dict:
    entry = {"name": resource["name"], "format": resource["file"].get("format", ""),
             "size": resource["file"].get("size"), "description": resource.get("description", "")}
    if not summary:
        entry["read"] = "not downloaded"
        return entry
    if summary.get("skipped") or summary.get("error"):
        entry["read"] = summary.get("skipped") or summary.get("error")
        return entry
    keep = ("columns", "rows", "sample", "header_years", "column_years", "text_years", "first_text", "members",
            "member_count", "top_level")
    entry.update({k: summary[k] for k in keep if k in summary})
    if "first_text" in entry:
        entry["first_text"] = entry["first_text"][:700]
    if "sheets" in summary:
        entry["sheets"] = {
            name: {k: s[k] for k in ("above_header", "columns", "rows", "sample", "header_years", "column_years",
                                     "text_years") if k in s}
            for name, s in list(summary["sheets"].items())[:3]
        }
        for s in entry["sheets"].values():
            s["columns"] = s.get("columns", [])[:30]
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-18")
    parser.add_argument("--size", type=int, default=26)
    args = parser.parse_args()
    base = HERE / "out" / f"dump-{args.day}"
    dump = json.loads((base / "dump.json").read_text())["datasets"]
    summaries_path = base / "files_summary.json"
    summaries = json.loads(summaries_path.read_text()) if summaries_path.exists() else {}
    planned = {}
    for row in json.loads((HERE / "out" / "before_after.json").read_text())["rows"]:
        if row["field"] == "Title" and row["after"].strip():
            planned[row["dataset_id"]] = row["after"].strip()
    packets = []
    for d in sorted((d for d in dump if d["status"] == "PUBLISHED"), key=lambda d: d["title"].casefold()):
        packets.append({
            "dataset_id": d["id"],
            "title_now": d["title"],
            "title_planned": planned.get(d["id"], d["title"]),
            "description": d["description"][:1200],
            "metadata": {m["item"]: m["value"] for m in d["metadata"]},
            "tags": [t["name"] for t in d["tags"]],
            "geographies": [g["name"] for g in d["geographies"]],
            "organization": (d["organization"] or {}).get("name", ""),
            "files": [file_evidence(r, summaries.get(r["id"])) for r in d["resources"][:8]],
            "more_files": max(0, len(d["resources"]) - 8),
        })
    out = base / "review"
    out.mkdir(exist_ok=True)
    for n in range(0, len(packets), args.size):
        (out / f"batch_{n // args.size + 1:02}.json").write_text(
            json.dumps(packets[n:n + args.size], ensure_ascii=False, indent=1))
    print(f"{len(packets)} published datasets in {(len(packets) + args.size - 1) // args.size} batches -> {out}")


if __name__ == "__main__":
    main()
