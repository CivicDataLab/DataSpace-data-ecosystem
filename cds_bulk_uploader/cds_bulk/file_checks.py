"""
check_files — every listed file is checked before anything reaches DataSpace.

The checks are DataSpace-Scrapers' own (cds_runner/checks), in the same order, stopping at a
file's first failure:

  1. it exists, and isn't empty;
  2. DataSpace accepts its format (CSV, JSON, PDF, XLSX, XLS, XML, ZIP), it isn't an HTML
     page saved under another name, and its bytes are what its extension says (libmagic —
     DataSpace itself checks the MIME type and refuses a mismatch);
  3. a ZIP or XLSX opens safely (no zip bomb, no paths that escape), and a table has data
     rows;
  4. its size against DataSpace's upload limit: a larger file is held for a person to upload
     on DataSpace's website (a warning, not an error);
  5. its SHA-256, so a re-upload sends only files that changed;
  6. for a table, the column names DataSpace will read, compared with the columns sheet.

Each failure is an error at the file's cell in the files sheet.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from cds_bulk.batch import Batch, ColumnRow, FileRow
from cds_bulk.columns import described, in_period
from cds_bulk.problems import Problem, error, warning
from cds_runner.checks.archives import check_archive
from cds_runner.checks.content import check_content
from cds_runner.checks.file_type import (
    check_content_matches_extension,
    check_extension,
    check_not_html_page,
    extension_of,
)
from cds_runner.checks.thresholds import DATASPACE_FORMATS
from cds_runner.columns import TABULAR_FORMATS, read_columns

MB = 1024 * 1024
ARCHIVE_FORMATS = {"ZIP", "XLSX"}
MAX_LISTED_COLUMNS = 8


@dataclass(frozen=True)
class CheckedFile:
    """A file that passed, with what the uploader needs to know about it."""

    row: FileRow
    format: str
    extension: str
    size: int
    sha256: str
    held: bool  # over the upload limit: checked, but left for a person to upload
    header: tuple[str, ...] | None  # a table's column names as DataSpace will read them


def check_files(batch: Batch, max_upload_bytes: int) -> tuple[list[CheckedFile], list[Problem]]:
    """The files that passed, and every problem with the files."""
    checked: list[CheckedFile] = []
    problems: list[Problem] = []
    for row in batch.files:
        result, problem = check_file(row, max_upload_bytes)
        if problem:
            problems.append(problem)
        if result is None:
            continue
        if result.held:
            message = (
                f"{result.size / MB:,.1f} MB is over the {max_upload_bytes // MB} MB upload limit: "
                "it will be held, not uploaded; upload it by hand on DataSpace's website"
            )
            problems.append(warning(row.ref("file"), message))
        checked.append(result)
    for dataset in batch.datasets:
        files = [file for file in checked if file.row.dataset_key == dataset.key]
        problems += compare_columns(dataset.key, files, batch.columns_of(dataset.key))
    return checked, problems


def check_file(row: FileRow, max_upload_bytes: int) -> tuple[CheckedFile | None, Problem | None]:
    """One file's checks, stopping at its first failure."""
    where, path = row.ref("file"), row.path
    if not path.exists():
        return None, error(where, f"no such file: {path}")
    if not path.is_file():
        return None, error(where, f"not a file: {path}")
    size = path.stat().st_size
    if size == 0:
        return None, error(where, "the file is empty")
    failure = (
        check_extension(path) or check_not_html_page(path) or check_content_matches_extension(path)
    )
    if failure is not None:
        return None, error(where, failure.reason)
    extension = extension_of(path)
    file_format = DATASPACE_FORMATS[extension]
    archive = check_archive(path) if file_format in ARCHIVE_FORMATS else None
    failure = archive or check_content(path, file_format)
    if failure is not None:
        return None, error(where, failure.reason)
    header: tuple[str, ...] | None = None
    problem: Problem | None = None
    if file_format in TABULAR_FORMATS:
        read = read_columns(path, file_format)
        if read.problem:
            problem = warning(where, f"DataSpace may not read its columns: {read.problem}")
        else:
            header = tuple(read.names)
    checked = CheckedFile(
        row=row,
        format=file_format,
        extension=extension,
        size=size,
        sha256=sha256_of(path),
        held=size > max_upload_bytes,
        header=header,
    )
    return checked, problem


def sha256_of(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def compare_columns(key: str, files: list[CheckedFile], columns: list[ColumnRow]) -> list[Problem]:
    """Warnings where the files' columns and the columns sheet disagree."""
    tables = [file for file in files if file.header is not None]
    if not tables:
        return []
    if not described(columns):
        message = (
            f"{key}: no columns described in the columns sheet; DataSpace will show its column "
            "table with no descriptions and no data dictionary is uploaded "
            "(`cds-bulk columns` lists them for you)"
        )
        return [warning(tables[0].row.ref("dataset_key"), message)]
    problems: list[Problem] = []
    names = {column.name for column in columns}
    seen: set[str] = set()
    for file in tables:
        assert file.header is not None
        seen.update(file.header)
        undescribed = [name for name in file.header if name not in names]
        if undescribed:
            listed = _list(undescribed)
            message = f"{len(undescribed)} column(s) not in the columns sheet: {listed}"
            problems.append(warning(file.row.ref("file"), message))
        expected = [c.name for c in columns if in_period(c, file.row.period)]
        missing = [name for name in expected if name not in file.header]
        if missing:
            message = f"the columns sheet describes column(s) this file lacks: {_list(missing)}"
            problems.append(warning(file.row.ref("file"), message))
    return problems


def _list(names: list[str]) -> str:
    shown = ", ".join(f"'{name}'" for name in names[:MAX_LISTED_COLUMNS])
    more = len(names) - MAX_LISTED_COLUMNS
    return f"{shown} and {more} more" if more > 0 else shown
