"""Download the data files of chosen datasets (GET only), to read their time period, columns and contents.

Needs out/dump-<day>/dump.json (dump_all.py). Each file's link on its admin page is an S3 link signed for
5 minutes, so the page is read again just before the download; the link is used at once, with a plain client
(no admin cookies), and never written down. Files are checked against the SHA-256 the platform keeps and go to
out/dump-<day>/files/<resource id>/; files already there are skipped.

Admin reads take turns (dump_all's hourly budget); S3 downloads run 8 at a time (they don't count against the
platform's limit).

    python fetch_files.py --datasets ids.txt [--max-mb 40] [--workers 8] [--any-format]
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath

import httpx

import admin_client
from admin_client import ReadOnlyAdmin
from dump_all import Budget

HERE = Path(__file__).resolve().parent
READABLE = {"CSV", "XLSX", "XLS", "JSON", "PDF", "ZIP", "TXT", "TSV", "ODS"}
admin_client.PAUSE_SECONDS = 0.25


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-18")
    parser.add_argument("--datasets", type=Path, required=True, help="file with one dataset id per line")
    parser.add_argument("--max-mb", type=float, default=40)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--any-format", action="store_true", help="also fetch formats outside READABLE")
    args = parser.parse_args()
    base = HERE / "out" / f"dump-{args.day}"
    dump = {d["id"]: d for d in json.loads((base / "dump.json").read_text())["datasets"]}
    wanted = [line.strip() for line in args.datasets.read_text().splitlines() if line.strip()]
    admin = ReadOnlyAdmin()
    admin.sign_in()
    admin_lock, log_lock = threading.Lock(), threading.Lock()
    budget = Budget(base / "raw", base / "files")
    plain = httpx.Client(timeout=300, follow_redirects=True, headers={"User-Agent": "cdl-dataset-audit/0.1"})
    log = base / "files.jsonl"

    def write(entry: dict) -> None:
        with log_lock, log.open("a") as out:
            out.write(json.dumps(entry) + "\n")

    def fetch(did: str, r: dict, target: Path, entry: dict) -> str:
        for attempt in range(3):
            with admin_lock:
                budget.spend()
                page = admin.get(f"/admin/api/resource/{r['id']}/change/").text
            link = re.search(r'Currently:\s*<a href="([^"]*)"', page)
            if not link:
                entry["skipped"] = "no link on the admin page"
                write(entry)
                return "skipped"
            response = plain.get(html.unescape(link.group(1)))
            if response.status_code == 403 and attempt < 2:  # link expired while queued
                continue
            response.raise_for_status()
            data = response.content
            entry["sha256_ok"] = hashlib.sha256(data).hexdigest() == r["file"].get("sha256")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            write(entry)
            return "downloaded"
        return "failed"

    jobs, counts = [], {"downloaded": 0, "already": 0, "skipped": 0, "failed": 0}
    with ThreadPoolExecutor(args.workers) as pool:
        for did in wanted:
            for r in dump[did]["resources"]:
                f = r["file"]
                fmt, size = (f.get("format") or "").upper(), f.get("size") or 0
                name = PurePosixPath(f.get("stored_as") or r["name"]).name
                target = base / "files" / r["id"] / name
                entry = {"dataset_id": did, "resource_id": r["id"], "name": name, "format": fmt, "size": size}
                if target.exists():
                    counts["already"] += 1
                elif (fmt not in READABLE and not args.any_format) or size > args.max_mb * 1024 * 1024 or not f.get("path"):
                    entry["skipped"] = "format" if fmt not in READABLE else ("too big" if size else "no file")
                    write(entry)
                    counts["skipped"] += 1
                else:
                    jobs.append(pool.submit(fetch, did, r, target, entry))
        for n, job in enumerate(as_completed(jobs), 1):
            try:
                counts[job.result()] += 1
            except Exception as error:
                counts["failed"] += 1
                print(f"  failed: {type(error).__name__}: {error}"[:200], flush=True)
            if n % 50 == 0:
                print(f"  {n}/{len(jobs)} files", flush=True)
    print(f"{counts} -> {base / 'files'}")


if __name__ == "__main__":
    main()
