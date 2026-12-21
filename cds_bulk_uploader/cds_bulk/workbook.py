"""
Reads a workbook into plain text cells, each with its address, and says what is wrong with
its shape: missing sheets or columns, and cells Excel changed.

The workbook is read with python-calamine (.xlsx, .xls, .ods), which runs no formulas and no
macros and gives back what each cell holds. Every value becomes text:

  - a whole number (Excel stores 2024 as 2024.0) becomes "2024";
  - yes/no cells (Excel's TRUE and FALSE) become "yes" and "no";
  - in an identifier or period column (Column.text), a date or a fraction is refused: Excel
    turns 2024-01 into 1 January 2024 and FY2023-24 survives only as text, so guessing back
    would publish the wrong period. The message says to format the column as Text and retype
    it. date_of_creation is the exception: a date there can only mean that day.

Rows that are entirely blank are skipped. Headers are matched without regard to case,
spaces or a trailing '*'; a header the layout doesn't know is reported and ignored.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

import python_calamine
from openpyxl.utils import get_column_letter

from cds_bulk.problems import Problem, error, warning
from cds_bulk.sheet_schema import BATCH, COLUMNS, DATASETS, FILES, Column, Sheet

READABLE_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".ods"}
# A date here is unambiguous: the day the source says the data was created.
DATE_COLUMNS = {"date_of_creation"}


@dataclass(frozen=True)
class Cell:
    value: str
    ref: str  # "datasets!C5"


@dataclass(frozen=True)
class RawRow:
    sheet: str
    number: int  # the row number Excel shows
    cells: dict[str, Cell]

    def get(self, name: str) -> str:
        cell = self.cells.get(name)
        return cell.value if cell else ""

    def ref(self, name: str) -> str:
        cell = self.cells.get(name)
        return cell.ref if cell else f"{self.sheet}!row {self.number}"

    @property
    def where(self) -> str:
        return f"{self.sheet}!row {self.number}"


@dataclass
class RawWorkbook:
    path: Path
    settings: dict[str, Cell] = field(default_factory=dict)  # the batch sheet
    rows: dict[str, list[RawRow]] = field(default_factory=dict)  # datasets, files, columns


def read_workbook(path: Path) -> tuple[RawWorkbook | None, list[Problem]]:
    """The workbook's cells as text, and every problem with its shape."""
    where = path.name
    if not path.is_file():
        return None, [error(where, "no such file")]
    if path.suffix.lower() not in READABLE_SUFFIXES:
        return None, [error(where, "not a workbook cds-bulk can read (.xlsx, .xls or .ods)")]
    try:
        book = python_calamine.CalamineWorkbook.from_path(str(path))
    except Exception as exc:  # noqa: BLE001 — calamine raises its own types for a bad file
        return None, [error(where, f"could not be opened as a workbook: {exc}")]

    problems: list[Problem] = []
    workbook = RawWorkbook(path)
    by_lower = {name.strip().lower(): name for name in book.sheet_names}

    batch = by_lower.get(BATCH.name)
    if batch is None:
        problems.append(error(BATCH.name, "the workbook has no 'batch' sheet"))
    else:
        grid = book.get_sheet_by_name(batch).to_python(skip_empty_area=False)
        workbook.settings, more = _read_settings(grid)
        problems += more

    for sheet in (DATASETS, FILES, COLUMNS):
        name = by_lower.get(sheet.name)
        if name is None:
            if sheet is COLUMNS:
                workbook.rows[sheet.name] = []
                continue
            problems.append(error(sheet.name, f"the workbook has no '{sheet.name}' sheet"))
            workbook.rows[sheet.name] = []
            continue
        grid = book.get_sheet_by_name(name).to_python(skip_empty_area=False)
        rows, more = _read_table(sheet, grid)
        workbook.rows[sheet.name] = rows
        problems += more
    return workbook, problems


def header_key(text: object) -> str:
    """How a header is matched: 'Dataset key*' and 'dataset_key' are the same column."""
    return "_".join(str(text).strip().rstrip("*").strip().lower().split())


def _read_settings(grid: Sequence[Sequence[object]]) -> tuple[dict[str, Cell], list[Problem]]:
    known: dict[str, Column] = {column.name: column for column in BATCH.columns}
    known.update({column.name: column for column in DATASETS.columns if column.defaultable})
    settings: dict[str, Cell] = {}
    problems: list[Problem] = []
    for index, row in enumerate(grid):
        number = index + 1
        name = header_key(row[0]) if row else ""
        if not name or (index == 0 and name == "setting"):
            continue
        column = known.get(name)
        ref = f"{BATCH.name}!A{number}"
        if column is None:
            problems.append(warning(ref, f"'{row[0]}' is not a setting cds-bulk reads; ignored"))
            continue
        raw = row[1] if len(row) > 1 else ""
        value_ref = f"{BATCH.name}!B{number}"
        value, problem = _text(raw, column, value_ref)
        if problem:
            problems.append(problem)
        if name in settings:
            problems.append(error(ref, f"'{name}' is set twice"))
        if value:
            settings[name] = Cell(value, value_ref)
    return settings, problems


def _read_table(
    sheet: Sheet, grid: Sequence[Sequence[object]]
) -> tuple[list[RawRow], list[Problem]]:
    problems: list[Problem] = []
    if not grid:
        return [], [error(sheet.name, "the sheet is empty; its first row must be the headers")]
    positions: dict[str, int] = {}
    for index, title in enumerate(grid[0]):
        name = header_key(title)
        if not name:
            continue
        ref = f"{sheet.name}!{get_column_letter(index + 1)}1"
        if name not in sheet.names:
            problems.append(warning(ref, f"'{title}' is not a column cds-bulk reads; ignored"))
        elif name in positions:
            problems.append(error(ref, f"'{name}' is a header twice"))
        else:
            positions[name] = index
    for column in sheet.columns:
        if column.required and column.name not in positions:
            problems.append(error(sheet.name, f"no '{column.name}' column in the header row"))

    rows: list[RawRow] = []
    for offset, values in enumerate(grid[1:]):
        number = offset + 2
        cells: dict[str, Cell] = {}
        filled = False
        for name, index in positions.items():
            raw = values[index] if index < len(values) else ""
            ref = f"{sheet.name}!{get_column_letter(index + 1)}{number}"
            value, problem = _text(raw, sheet.column(name), ref)
            if problem:
                problems.append(problem)
            filled = filled or bool(value) or problem is not None
            cells[name] = Cell(value, ref)  # blank too, so a missing value has its cell
        if filled:
            rows.append(RawRow(sheet.name, number, cells))
    return rows, problems


def _text(raw: object, column: Column, ref: str) -> tuple[str, Problem | None]:
    """A cell's value as text, or the reason it can't be trusted."""
    if raw is None:
        return "", None
    if isinstance(raw, bool):
        return ("yes" if raw else "no"), None
    if isinstance(raw, int):
        return str(raw), None
    if isinstance(raw, float):
        if raw.is_integer():
            return str(int(raw)), None
        if column.text:
            return "", error(
                ref,
                f"Excel stored this as the number {raw}; format the column as Text and type the "
                "value again",
            )
        return repr(raw), None
    if isinstance(raw, (datetime, date)):
        day = raw.date() if isinstance(raw, datetime) else raw
        if column.name in DATE_COLUMNS:
            return day.isoformat(), None
        if column.text:
            return "", error(
                ref,
                f"Excel turned this into the date {day.isoformat()}; format the column as Text "
                "and type it again as you meant it (2024-01 for a month, 2024-01-15 for a day, "
                "FY2023-24 for a financial year)",
            )
        return day.isoformat(), None
    if isinstance(raw, (time, timedelta)):
        return "", error(ref, "Excel stored this as a time; format the column as Text")
    text = str(raw).replace("\r\n", "\n").strip()
    if column.name != "caveats":
        text = " ".join(text.split()) if "\n" in text else text
    return text, None
