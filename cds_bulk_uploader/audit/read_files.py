"""Read the downloaded data files (offline): columns, rows, samples and the years they cover.

Reads out/dump-<day>/files/<resource id>/<file> (fetch_files.py); writes out/dump-<day>/files_summary.json with one
entry per file: format, columns, row count, three sample rows, and year evidence:
  header_years   years in column names (wide tables: "2019-20", "2020")
  column_years   {column: [first, last, distinct]} for year, date, period and financial-year columns
  text_years     the most frequent years in a PDF's first pages, or in a zip's file names
Files are data, never run: CSVs are read with the csv module, spreadsheets with calamine, PDFs with
pdftotext (first 4 pages), zips only listed.

    python read_files.py [--day 2026-12-18]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
YEAR = re.compile(r"(?<![\d.])((?:19|20)\d{2})(?:\s*[-–/]\s*((?:19|20)?\d{2}))?(?![\d.])")
TIME_COLUMN = re.compile(r"year|yr\b|\bfy\b|financial|period|date|month|time|session|season", re.I)
MAX_ROWS = 300_000
csv.field_size_limit(1 << 30)


def years_in(text: str) -> list[str]:
    found = []
    for start, end in YEAR.findall(str(text)):
        if 1900 <= int(start) <= 2035:
            found.append(f"{start}-{end}" if end else start)
    return found


def first_year(value: str) -> int | None:
    match = YEAR.search(str(value))
    return int(match.group(1)) if match and 1900 <= int(match.group(1)) <= 2035 else None


def table_summary(header: list[str], rows: list[list[str]]) -> dict:
    header = [str(h).strip() for h in header]
    columns: dict[str, list] = {}
    for i, name in enumerate(header):
        if not TIME_COLUMN.search(name):
            continue
        values = [r[i] for r in rows if i < len(r) and str(r[i]).strip()]
        years = sorted({y for v in values if (y := first_year(v))})
        if years:
            labels = sorted({years_in(v)[0] for v in values if years_in(v)})
            columns[name] = [labels[0], labels[-1], len(labels)]
    return {
        "columns": header[:60], "column_count": len(header), "rows": len(rows),
        "sample": [[str(c)[:60] for c in r[:12]] for r in rows[:3]],
        "header_years": sorted({y for h in header for y in years_in(h)}),
        "column_years": columns,
    }


def read_csv(path: Path) -> dict:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    header = next(reader, [])
    rows = [row for _, row in zip(range(MAX_ROWS), reader)]
    return table_summary(header, rows)


def read_sheet(path: Path) -> dict:
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_path(str(path))
    sheets = {}
    for name in book.sheet_names[:6]:
        data = book.get_sheet_by_name(name).to_python(skip_empty_area=True)
        data = [r for r in data if any(str(c).strip() for c in r)]
        if not data:
            continue
        # The header is the first row with at least half its cells filled (titles often sit above it).
        width = max(len(r) for r in data[:30])
        start = next((i for i, r in enumerate(data[:30]) if sum(1 for c in r if str(c).strip()) >= width / 2), 0)
        summary = table_summary([str(c) for c in data[start]], [[str(c) for c in r] for r in data[start + 1:]])
        summary["above_header"] = [" ".join(str(c) for c in r if str(c).strip())[:200] for r in data[:start]]
        summary["text_years"] = Counter(y for r in data[:start + 1] for c in r for y in years_in(c)).most_common(6)
        sheets[name] = summary
    return {"sheets": sheets, "sheet_names": book.sheet_names}


def read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    if isinstance(data, dict):
        for key in ("data", "records", "rows", "features", "items"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if isinstance(data, list) and data and isinstance(data[0], dict):
        rows = [r.get("properties", r) if isinstance(r, dict) else {} for r in data[:MAX_ROWS]]
        header = list(rows[0])
        return table_summary(header, [[str(r.get(h, "")) for h in header] for r in rows])
    return {"top_level": list(data)[:40] if isinstance(data, dict) else type(data).__name__,
            "text_years": Counter(years_in(json.dumps(data)[:200000])).most_common(8)}


def read_pdf(path: Path) -> dict:
    text = subprocess.run(["pdftotext", "-l", "4", "-layout", str(path), "-"], capture_output=True, text=True,
                          timeout=120).stdout
    return {"text_years": Counter(years_in(text)).most_common(8), "first_text": " ".join(text.split())[:1500]}


def read_zip(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    return {"members": names[:40], "member_count": len(names),
            "text_years": Counter(y for n in names for y in years_in(n)).most_common(8)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default="2026-12-18")
    args = parser.parse_args()
    base = HERE / "out" / f"dump-{args.day}"
    log = {}
    for line in (base / "files.jsonl").read_text().splitlines():
        entry = json.loads(line)
        log[entry["resource_id"]] = entry
    out = {}
    for folder in sorted((base / "files").iterdir()):
        for path in folder.iterdir():
            entry = dict(log.get(folder.name, {}))
            fmt = (entry.get("format") or path.suffix.lstrip(".")).upper()
            try:
                if fmt in ("CSV", "TSV", "TXT"):
                    entry.update(read_csv(path))
                elif fmt in ("XLSX", "XLS", "ODS"):
                    entry.update(read_sheet(path))
                elif fmt == "JSON":
                    entry.update(read_json(path))
                elif fmt == "PDF":
                    entry.update(read_pdf(path))
                elif fmt == "ZIP":
                    entry.update(read_zip(path))
            except Exception as error:  # a broken file is reported, not fatal
                entry["error"] = f"{type(error).__name__}: {error}"[:300]
            out[folder.name] = entry
    (base / "files_summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"{len(out)} files read -> {base / 'files_summary.json'}")


if __name__ == "__main__":
    main()
