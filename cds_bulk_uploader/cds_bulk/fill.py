"""
Helpers that fill in the tedious parts of a workbook. Each keeps a copy of the workbook as it
was (<name>.xlsx.bak) and only ever adds rows; it never changes a row you wrote.

  scan     for every dataset with a `folder`, adds a files row for each file in it (and its
           subfolders) that the files sheet doesn't list yet, with the period read from the
           file name when the name holds exactly one (rainfall_2023.csv → 2023,
           budget_FY2023-24.xlsx → FY2023-24). A period it can't read is left blank for you;
           check every period it fills in.
  columns  for every dataset, reads the column names of its table files (the way DataSpace
           will) and adds a columns row for each one not described yet, for you to describe.

Both need an .xlsx workbook (save an .xls or .ods as .xlsx first).
"""

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from cds_bulk.batch import Batch, build_batch
from cds_bulk.problems import Problem, errors
from cds_bulk.workbook import RawWorkbook, header_key, read_workbook
from cds_runner.checks.thresholds import DATASPACE_FORMATS
from cds_runner.columns import TABULAR_FORMATS, read_columns
from cds_toolkit.periods import PeriodError, parse_period

TEXT = "@"


class FillError(Exception):
    """The workbook can't be filled in (not .xlsx, or its sheets can't be read)."""


@dataclass
class ScanResult:
    added: int = 0
    without_period: int = 0
    datasets: int = 0
    problems: list[Problem] = field(default_factory=list)


@dataclass
class ColumnsResult:
    added: int = 0
    datasets: int = 0
    unreadable: list[str] = field(default_factory=list)


def scan(path: Path) -> ScanResult:
    (batch, raw), result = _load(path), ScanResult()
    listed = {
        (batch.data_folder / row.get("file")).resolve()
        for row in raw.rows.get("files", [])
        if row.get("file")
    }
    rows: list[dict[str, str]] = []
    for dataset in batch.datasets:
        if not dataset.folder:
            continue
        folder = (batch.data_folder / dataset.folder).resolve()
        if not folder.is_dir():
            continue
        result.datasets += 1
        for found in sorted(folder.rglob("*")):
            if not _is_data_file(found) or found.resolve() in listed:
                continue
            period = _period_from_name(found.stem)
            result.without_period += period == ""
            rows.append(
                {
                    "dataset_key": dataset.key,
                    "file": _relative(found, batch.data_folder),
                    "period": period,
                }
            )
    result.added = len(rows)
    if rows:
        _append(path, "files", rows)
    return result


def columns(path: Path) -> ColumnsResult:
    (batch, raw), result = _load(path), ColumnsResult()
    rows: list[dict[str, str]] = []
    for dataset in batch.datasets:
        known = {
            row.get("name")
            for row in raw.rows.get("columns", [])
            if row.get("dataset_key") == dataset.key
        }
        found: list[str] = []
        listed = [
            row.get("file")
            for row in raw.rows.get("files", [])
            if row.get("dataset_key") == dataset.key and row.get("file")
        ]
        for written in listed:
            file_path = (batch.data_folder / written).resolve()
            file_format = DATASPACE_FORMATS.get(file_path.suffix.lower().lstrip("."))
            if file_format not in TABULAR_FORMATS or not file_path.is_file():
                continue
            header = read_columns(file_path, file_format)
            if header.problem:
                result.unreadable.append(f"{written}: {header.problem}")
                continue
            found += [name for name in header.names if name not in found]
        new = [name for name in found if name not in known]
        if new:
            result.datasets += 1
        rows += [{"dataset_key": dataset.key, "name": name} for name in new]
    result.added = len(rows)
    if rows:
        _append(path, "columns", rows)
    return result


def _load(path: Path) -> tuple[Batch, RawWorkbook]:
    if path.suffix.lower() != ".xlsx":
        raise FillError("save the workbook as .xlsx first; cds-bulk only adds rows to .xlsx")
    raw, problems = read_workbook(path)
    if raw is None:
        raise FillError("; ".join(str(problem) for problem in problems))
    batch, more = build_batch(raw)
    blocking = [p for p in errors([*problems, *more]) if p.where.startswith(("batch", "datasets"))]
    if blocking:
        listed = "\n".join(f"  {problem}" for problem in blocking)
        raise FillError(f"fix the batch and datasets sheets first:\n{listed}")
    return batch, raw


def _is_data_file(path: Path) -> bool:
    return (
        path.is_file()
        and not any(part.startswith(".") for part in path.parts)
        and path.suffix.lower().lstrip(".") in DATASPACE_FORMATS
        and not path.name.startswith("~$")
    )


def _period_from_name(stem: str) -> str:
    """The one period a file name holds, canonically written; blank if none or several."""
    try:
        return parse_period(stem.replace("_", " ")).canonical
    except PeriodError:
        return ""


def _relative(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _append(path: Path, sheet_name: str, rows: list[dict[str, str]]) -> None:
    shutil.copyfile(path, path.with_name(path.name + ".bak"))
    book = load_workbook(path)
    names = {name.lower(): name for name in book.sheetnames}
    if sheet_name not in names:
        raise FillError(f"the workbook has no '{sheet_name}' sheet")
    ws = book[names[sheet_name]]
    positions = {header_key(cell.value): cell.column for cell in ws[1] if cell.value}
    row = _last_filled_row(ws) + 1
    for values in rows:
        for name, value in values.items():
            if name in positions and value != "":
                cell = ws.cell(row, positions[name], value)
                cell.number_format = TEXT
        row += 1
    book.save(path)


def _last_filled_row(ws: Worksheet) -> int:
    """The last row with a value (pre-formatted empty rows don't count)."""
    for row in range(ws.max_row, 0, -1):
        if any(cell.value not in (None, "") for cell in ws[row]):
            return row
    return 1
