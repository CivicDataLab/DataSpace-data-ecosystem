"""
The columns of a tabular file, read the way DataSpace reads them.

Trimmed from DataSpace-Scrapers' cds_runner/columns.py: only read_columns and what it needs,
without the comparison against metadata.yaml. The two size limits are copied from that
repo's cds_runner/checks/thresholds.py.

DataSpace builds a column table for every CSV, XLS, XLSX and JSON file it receives. It
reads the file with pandas — a CSV's header row, the first sheet's first row, a JSON
list's keys — where an empty name becomes "Unnamed: <n>" and a repeat "<name>.1"; then it
removes double quotes from the names, turns line breaks and tabs into spaces and numbers
any new repeats ("<name>_1"). read_columns() does the same without pandas, so the names
can be known before the uploader writes descriptions onto DataSpace's table.

Files are hostile: a CSV header is read from its first megabyte only, a spreadsheet with
python-calamine (no formulas or macros run), and JSON only under the parse limit.
"""

import codecs
import csv
import io
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import python_calamine

MB = 1024 * 1024
MAX_PARSE_BYTES = 50 * MB
CSV_SNIFF_BYTES = 1 * MB

TABULAR_FORMATS = {"CSV", "XLSX", "XLS", "JSON"}


@dataclass(frozen=True)
class Header:
    """The column names DataSpace will show for a file, or why they could not be read."""

    names: list[str]
    problem: str | None = None


def read_columns(path: Path, file_format: str) -> Header:
    """The names DataSpace will give this file's columns."""
    match file_format:
        case "CSV":
            raw = _csv_header(path)
        case "XLSX" | "XLS":
            raw = _spreadsheet_header(path)
        case "JSON":
            raw = _json_header(path)
        case _:
            return Header([], f"a {file_format} file has no columns")
    if isinstance(raw, str):
        return Header([], raw)
    return Header(_dataspace_names(_pandas_names(raw)))


def _csv_header(path: Path) -> list[str] | str:
    with path.open("rb") as handle:
        head = handle.read(CSV_SNIFF_BYTES)
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(head, final=False)
    except UnicodeDecodeError:
        return "not UTF-8, so DataSpace cannot read its columns"
    # Like pandas, skip empty lines above the header.
    first = next((row for row in csv.reader(io.StringIO(text)) if row), None)
    return first if first else "no header row"


def _spreadsheet_header(path: Path) -> list[str] | str:
    if path.stat().st_size > MAX_PARSE_BYTES:
        return "too large to read its columns here"
    try:
        workbook = python_calamine.load_workbook(str(path))
        rows = workbook.get_sheet_by_index(0).iter_rows()
        first = next(iter(rows), None)
    except (python_calamine.CalamineError, ValueError, OSError, IndexError) as error:
        return f"its first sheet cannot be read: {error}"
    return [_cell_text(cell) for cell in first] if first else "its first sheet is empty"


def _json_header(path: Path) -> list[str] | str:
    if path.stat().st_size > MAX_PARSE_BYTES:
        return "too large to read its columns here"
    try:
        data = json.loads(path.read_bytes())
    except (ValueError, RecursionError):
        return "not valid JSON"
    if isinstance(data, list):
        if data and all(isinstance(row, dict) for row in data):
            return list(dict.fromkeys(str(key) for row in data for key in row))
        if data and all(isinstance(row, list) for row in data):
            return [str(i) for i in range(max(len(row) for row in data))]
        return ["0"]
    if isinstance(data, dict) and any(isinstance(v, (list, dict)) for v in data.values()):
        return [str(key) for key in data]
    return "a JSON object of single values, which DataSpace cannot read as a table"


def _cell_text(cell: object) -> str:
    if cell is None or cell == "":
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    if isinstance(cell, datetime):
        return cell.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(cell, date):
        return f"{cell.isoformat()} 00:00:00"
    return str(cell)


def _pandas_names(raw: Iterable[str]) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for index, name in enumerate(raw):
        name = name or f"Unnamed: {index}"
        if name in seen:
            seen[name] += 1
            name = f"{name}.{seen[name]}"
        else:
            seen[name] = 0
        names.append(name)
    return names


def _dataspace_names(names: list[str]) -> list[str]:
    cleaned = [name.replace('"', "").replace("\n", " ").replace("\t", " ") for name in names]
    counts: dict[str, int] = {}
    result = []
    for name in cleaned:
        repeat = counts.get(name, 0)
        counts[name] = repeat + 1
        result.append(f"{name}_{repeat}" if repeat else name)
    return result
