"""
Does the file hold data, and can it be read safely?

  - CSV, XLSX, XLS: at least one data row under a header (two non-empty rows) in some sheet.
    A table with only headers is a website error — the site gave us an empty result.
  - JSON: parses, and is not an empty list or object.
  - XML: parses with defusedxml; entity declarations or external references are suspicious
    (they are how "billion laughs" and file-reading attacks work).
  - PDF: libmagic has already confirmed it; nothing more here.

Spreadsheets are read with python-calamine (no macros, no formulas run), scanning only the
first rows of the first sheets. Spreadsheets, JSON and XML over the parse limit (50 MB) are
not opened here — they are held for a manual upload anyway — so the runner's memory stays
bounded.
"""

import json
from pathlib import Path

import python_calamine
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeElementTree

from cds_runner.checks.thresholds import (
    CSV_SNIFF_BYTES,
    MAX_PARSE_BYTES,
    MAX_ROWS_TO_SCAN,
    MAX_SHEETS_TO_SCAN,
    MIN_TABLE_ROWS,
)
from cds_runner.checks.verdicts import Failure

NO_DATA_ROWS = Failure(outcome="website_error", reason="the spreadsheet has no data rows")
CSV_SEPARATORS = ",;\t|\"' "


def check_content(path: Path, file_format: str) -> Failure | None:
    """The content check for this format, or None when there is nothing more to check."""
    match file_format:
        case "CSV":
            return check_csv_has_data_rows(path)
        case "XLSX" | "XLS":
            return check_spreadsheet_has_data_rows(path)
        case "JSON":
            return check_json(path)
        case "XML":
            return check_xml(path)
        case _:
            return None


def check_csv_has_data_rows(path: Path) -> Failure | None:
    with path.open("rb") as handle:
        head = handle.read(CSV_SNIFF_BYTES)
    text = head.decode(
        "utf-16" if head.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", errors="replace"
    )
    rows = [line for line in text.splitlines() if line.strip(CSV_SEPARATORS)]
    return None if len(rows) >= MIN_TABLE_ROWS else NO_DATA_ROWS


def check_spreadsheet_has_data_rows(path: Path) -> Failure | None:
    if path.stat().st_size > MAX_PARSE_BYTES:
        return None
    try:
        workbook = python_calamine.load_workbook(str(path))
        for index, _ in enumerate(workbook.sheet_names[:MAX_SHEETS_TO_SCAN]):
            filled = 0
            for row_number, row in enumerate(workbook.get_sheet_by_index(index).iter_rows()):
                if row_number >= MAX_ROWS_TO_SCAN:
                    break
                filled += any(cell not in ("", None) for cell in row)
                if filled >= MIN_TABLE_ROWS:
                    return None
    except (python_calamine.CalamineError, ValueError, OSError) as error:
        return Failure(outcome="corrupt", reason=f"the spreadsheet cannot be opened: {error}")
    return NO_DATA_ROWS


def check_json(path: Path) -> Failure | None:
    if path.stat().st_size > MAX_PARSE_BYTES:
        return None
    try:
        data = json.loads(path.read_bytes())
    except (ValueError, RecursionError) as error:
        return Failure(outcome="corrupt", reason=f"not valid JSON: {error}")
    if data in ([], {}, None):
        return Failure(outcome="website_error", reason="the JSON has no records")
    return None


def check_xml(path: Path) -> Failure | None:
    if path.stat().st_size > MAX_PARSE_BYTES:
        return None
    try:
        SafeElementTree.parse(str(path))
    except DefusedXmlException:
        return Failure(
            outcome="suspicious", reason="the XML declares entities or external references"
        )
    except SafeElementTree.ParseError as error:
        return Failure(outcome="corrupt", reason=f"not valid XML: {error}")
    return None
