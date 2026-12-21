"""
write_template — a blank workbook ready to fill in, laid out from sheet_schema.

  - README first: the steps, then every sheet's columns with what to write.
  - Every header carries its help as a comment, and the header row stays in view.
  - Identifier and period columns are formatted as Text, so Excel keeps 2024-01 as typed
    instead of turning it into a date.
  - Single-value columns with a fixed list (licence, sectors, frequency, smallest unit,
    time step, a column's type, key) get a dropdown, read from the hidden `lists` sheet,
    which holds DataSpace's current names from dataspace/reference.json. A value outside the
    list only warns, so a grid size or a new name can still be typed.
"""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from cds_bulk.sheet_schema import (
    BATCH,
    COLUMN_TYPES,
    COLUMNS,
    DATASETS,
    FILES,
    FREQUENCIES,
    LANGUAGES,
    LISTS_SHEET,
    README_SHEET,
    SHEETS,
    SMALLEST_UNITS,
    TIME_STEPS,
    YES_NO,
    Column,
    Sheet,
    defaultable_columns,
)
from cds_runner.reference import Reference

TEXT = "@"
ROWS = 1000  # rows pre-formatted (Text) and covered by the dropdowns
HEADER_FILL = PatternFill("solid", fgColor="DDE7F0")
REQUIRED_FILL = PatternFill("solid", fgColor="F6D9B8")
BOLD = Font(bold=True)
WRAP = Alignment(wrap_text=True, vertical="top")

STEPS = (
    "1. batch sheet: set project (a kebab-case name, never changed later) and data_folder.",
    "   Any dataset column marked 'default allowed' can be set there once for every dataset.",
    "2. datasets sheet: one row per dataset. Orange headers are required (or defaulted).",
    "3. files sheet: one row per file, with its period. `cds-bulk scan <workbook>` lists the",
    "   files in each dataset's folder for you and guesses their periods: check every one.",
    "4. columns sheet: `cds-bulk columns <workbook>` lists every column in the files; write",
    "   what each one holds.",
    "5. `cds-bulk check <workbook>`: fix every error; read every warning.",
    "6. `cds-bulk preview <workbook>`: read preview.md, exactly what DataSpace will receive.",
    "7. `cds-bulk upload <workbook>`: new datasets arrive as drafts for the data team to",
    "   check and publish. Run it again at any time: it sends only what is missing or changed.",
    "",
    "Periods: write 2024 (a year), FY2023-24 (a financial year), 2024-Q1, FY2024-25-Q1,",
    "2024-01 (a month) or 2024-01-15 (a day): the period the data describes, never today's date.",
    "Several values in one cell (geographies, tags, districts, languages): separate them with ;",
    "Full guide: docs/filling-the-sheet.md in the cds-bulk repository.",
)


def write_template(path: Path, reference: Reference) -> None:
    """A blank workbook at `path`, with dropdowns from `reference`."""
    book = Workbook()
    readme = book.active
    assert readme is not None
    readme.title = README_SHEET
    _readme(readme)
    lists = _lists(book.create_sheet(LISTS_SHEET), reference)
    _batch(book.create_sheet(BATCH.name), lists)
    for sheet in (DATASETS, FILES, COLUMNS):
        _table(book.create_sheet(sheet.name), sheet, lists)
    book.move_sheet(LISTS_SHEET, offset=len(book.sheetnames))
    book[LISTS_SHEET].sheet_state = "hidden"
    book.active = 1
    book.save(path)


def _readme(ws: Worksheet) -> None:
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 110
    ws.append(["cds-bulk workbook: datasets to upload to CivicDataSpace"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    for line in STEPS:
        ws.append([line])
    for sheet in SHEETS:
        ws.append([])
        ws.append([f"Sheet: {sheet.name}"])
        ws.cell(ws.max_row, 1).font = BOLD
        ws.append([sheet.help])
        ws.append(["column", "required", "what to write"])
        for cell in ws[ws.max_row]:
            cell.font = BOLD
        for column in sheet.columns:
            ws.append([column.name, "yes" if column.required else "", _help(column)])
            ws.cell(ws.max_row, 3).alignment = WRAP


def _lists(ws: Worksheet, reference: Reference) -> dict[str, str]:
    """Writes each list in its own column; returns list name → its range for a dropdown."""
    columns: dict[str, list[str]] = {
        "sectors": sorted(sector.name for sector in reference.sectors),
        "licenses": list(reference.licenses),
        "frequencies": list(FREQUENCIES),
        "smallest_units": list(SMALLEST_UNITS),
        "time_steps": list(TIME_STEPS),
        "column_types": list(COLUMN_TYPES),
        "yes_no": list(YES_NO),
        "geographies": sorted({geography.name for geography in reference.geographies}),
        "languages": list(LANGUAGES),
        "existing_tags": list(reference.tags),
    }
    ranges: dict[str, str] = {}
    for index, (name, values) in enumerate(columns.items(), start=1):
        letter = get_column_letter(index)
        ws.cell(1, index, name).font = BOLD
        for row, value in enumerate(values, start=2):
            ws.cell(row, index, value)
        last = max(len(values) + 1, 2)
        ranges[name] = f"'{LISTS_SHEET}'!${letter}$2:${letter}${last}"
    return ranges


def _batch(ws: Worksheet, lists: dict[str, str]) -> None:
    ws.append(["setting", "value", "what it is"])
    _style_header(ws, 3)
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 100
    settings = [*BATCH.columns, *defaultable_columns()]
    for column in settings:
        ws.append([column.name, "", _help(column)])
        row = ws.max_row
        ws.cell(row, 3).alignment = WRAP
        if column.required:
            ws.cell(row, 1).fill = REQUIRED_FILL
        if column.text:
            ws.cell(row, 2).number_format = TEXT
        if column.choices:
            _dropdown(ws, lists[column.choices], f"B{row}")
    ws.freeze_panes = "A2"


def _table(ws: Worksheet, sheet: Sheet, lists: dict[str, str]) -> None:
    ws.append(sheet.names)
    _style_header(ws, len(sheet.columns))
    for index, column in enumerate(sheet.columns, start=1):
        letter = get_column_letter(index)
        header = ws.cell(1, index)
        header.comment = Comment(_help(column), "cds-bulk", width=320, height=160)
        if column.required:
            header.fill = REQUIRED_FILL
        ws.column_dimensions[letter].width = column.width
        if column.text:
            for row in range(2, ROWS + 2):
                ws.cell(row, index).number_format = TEXT
        if column.choices:
            _dropdown(ws, lists[column.choices], f"{letter}2:{letter}{ROWS + 1}")
    ws.freeze_panes = "A2"


def _dropdown(ws: Worksheet, source: str, cells: str) -> None:
    validation = DataValidation(
        type="list",
        formula1=f"={source}",
        allow_blank=True,
        showErrorMessage=True,
        errorStyle="warning",
        errorTitle="Not in the list",
        error="This is not one of the names in the list. Keep it only if you are sure.",
    )
    ws.add_data_validation(validation)
    validation.add(cells)


def _style_header(ws: Worksheet, count: int) -> None:
    for index in range(1, count + 1):
        cell = ws.cell(1, index)
        cell.font = BOLD
        cell.fill = HEADER_FILL


def _help(column: Column) -> str:
    notes = []
    if column.multi:
        notes.append("several values, separated by ;")
    if column.defaultable:
        notes.append("default allowed: a blank cell takes the batch sheet's value")
    if column.example:
        notes.append(f"example: {column.example}")
    return column.help + (f" ({'; '.join(notes)})" if notes else "")
