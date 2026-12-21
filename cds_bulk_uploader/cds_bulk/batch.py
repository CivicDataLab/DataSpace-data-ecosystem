"""
The workbook as datasets, files and columns: batch defaults applied, every value in its
place, and the problems that need no DataSpace list to find (blank required cells, keys that
aren't kebab-case, periods that aren't periods, files listed for an unknown dataset, two files
for one period).

Defaults work like DataSpace-Scrapers' metadata.yaml: a blank dataset cell takes the batch
sheet's value; a dataset that names any sector of its own uses only its own sectors, and a
list cell (geographies, tags, districts, languages) replaces the default list.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from cds_bulk.problems import Problem, error
from cds_bulk.sheet_schema import COLUMN_TYPES, DATASETS, LIST_SEPARATOR
from cds_bulk.workbook import Cell, RawRow, RawWorkbook
from cds_toolkit.periods import PeriodError, parse_canonical

KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_KEY_CHARS = 80
MAX_PART_CHARS = 60
SECTOR_COLUMNS = ("sector_1", "sector_2", "sector_3")
YES = {"yes", "y", "true", "1", "x"}
NO = {"no", "n", "false", "0", ""}
PERIOD_HELP = (
    "write the period the data describes as 2024, FY2023-24, 2024-Q1, FY2024-25-Q1, 2024-01 or "
    "2024-01-15 (for a one-off snapshot, the year or date the data is about; never today's date)"
)


@dataclass(frozen=True)
class DatasetRow:
    key: str
    title: str
    summary: str
    method: str | None
    caveats: list[str]
    publisher: str | None
    source_website: str
    license: str
    sectors: list[str]
    geographies: list[str]
    tags: list[str]
    smallest_unit: str | None
    districts: list[str]
    frequency: str | None
    coverage_start: str | None
    coverage_end: str | None
    time_step: str | None
    languages: list[str]
    date_of_creation: str | None
    resource_name: str
    folder: str | None
    files_expected: int | None
    refs: dict[str, str] = field(compare=False)

    def ref(self, name: str) -> str:
        return self.refs.get(name, self.refs["key"])


@dataclass(frozen=True)
class FileRow:
    dataset_key: str
    file: str  # as written in the workbook
    path: Path  # resolved against data_folder
    period: str
    part: str | None
    source_url: str
    refs: dict[str, str] = field(compare=False)

    @property
    def slot(self) -> tuple[str, str | None]:
        return (self.period, self.part)

    def ref(self, name: str) -> str:
        return self.refs.get(name, self.refs["file"])


@dataclass(frozen=True)
class ColumnRow:
    """One described column. Same attributes as DataSpace-Scrapers' ColumnConfig, so
    cds_runner.dictionary builds the data dictionary from it unchanged."""

    dataset_key: str
    name: str
    description: str
    type: str
    unit: str | None
    allowed_values: str | None
    key: bool
    notes: str | None
    first_period: str | None
    last_period: str | None
    refs: dict[str, str] = field(compare=False)

    def ref(self, name: str) -> str:
        return self.refs.get(name, self.refs["name"])


@dataclass
class Batch:
    workbook: Path
    project: str
    project_ref: str
    data_folder: Path
    datasets: list[DatasetRow]
    files: list[FileRow]
    columns: list[ColumnRow]

    def files_of(self, key: str) -> list[FileRow]:
        return [file for file in self.files if file.dataset_key == key]

    def columns_of(self, key: str) -> list[ColumnRow]:
        return [column for column in self.columns if column.dataset_key == key]


def build_batch(raw: RawWorkbook) -> tuple[Batch, list[Problem]]:
    """The workbook's datasets, files and columns, and every problem found on the way."""
    problems: list[Problem] = []
    settings = raw.settings

    project_cell = settings.get("project")
    project = project_cell.value if project_cell else ""
    project_ref = project_cell.ref if project_cell else "batch!B"
    if not project:
        problems.append(error("batch", "set 'project' (a kebab-case name for this workbook)"))
    elif not KEBAB.match(project) or len(project) > MAX_KEY_CHARS:
        problems.append(error(project_ref, "the project must be kebab-case, such as 'kerala-rain'"))

    data_folder = raw.path.parent
    folder_cell = settings.get("data_folder")
    if folder_cell:
        data_folder = (raw.path.parent / Path(folder_cell.value).expanduser()).resolve()
        if not data_folder.is_dir():
            problems.append(error(folder_cell.ref, f"no such folder: {data_folder}"))

    if "datasets" in raw.rows and not raw.rows["datasets"]:
        problems.append(error("datasets", "no datasets yet: write one row per dataset"))
    datasets: list[DatasetRow] = []
    seen_keys: dict[str, str] = {}
    for row in raw.rows.get("datasets", []):
        dataset, more = _dataset(row, settings)
        problems += more
        if dataset is None:
            continue
        if dataset.key in seen_keys:
            problems.append(error(dataset.ref("key"), f"key also used at {seen_keys[dataset.key]}"))
            continue
        seen_keys[dataset.key] = dataset.ref("key")
        datasets.append(dataset)
    by_key = {dataset.key: dataset for dataset in datasets}

    files: list[FileRow] = []
    seen_slots: dict[tuple[str, str, str | None], str] = {}
    for row in raw.rows.get("files", []):
        file, more = _file(row, by_key, data_folder)
        problems += more
        if file is None:
            continue
        slot = (file.dataset_key, file.period, file.part)
        if slot in seen_slots:
            where = file.ref("part") if file.part else file.ref("period")
            message = (
                f"{file.dataset_key} already has a file for this period"
                f"{' and part' if file.part else ''} at {seen_slots[slot]}; give each file of "
                "one period a different part"
            )
            problems.append(error(where, message))
            continue
        seen_slots[slot] = file.ref("file")
        files.append(file)

    for dataset in datasets:
        count = sum(1 for file in files if file.dataset_key == dataset.key)
        if count == 0:
            message = "no files listed for this dataset in the files sheet"
            problems.append(error(dataset.ref("key"), message))
        if dataset.files_expected is not None and count != dataset.files_expected:
            message = f"{dataset.files_expected} files expected, but the files sheet lists {count}"
            problems.append(error(dataset.ref("files_expected"), message))

    columns: list[ColumnRow] = []
    seen_columns: dict[tuple[str, str], str] = {}
    for row in raw.rows.get("columns", []):
        column, more = _column(row, by_key)
        problems += more
        if column is None:
            continue
        name = (column.dataset_key, column.name)
        if name in seen_columns:
            message = f"'{column.name}' is already described at {seen_columns[name]}"
            problems.append(error(column.ref("name"), message))
            continue
        seen_columns[name] = column.ref("name")
        columns.append(column)

    batch = Batch(raw.path, project, project_ref, data_folder, datasets, files, columns)
    return batch, problems


def split_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(LIST_SEPARATOR) if item.strip()]


def _dataset(row: RawRow, settings: dict[str, Cell]) -> tuple[DatasetRow | None, list[Problem]]:
    problems: list[Problem] = []
    values: dict[str, str] = {}
    refs: dict[str, str] = {}
    for column in DATASETS.columns:
        cell = row.cells.get(column.name)
        if cell and cell.value:
            values[column.name], refs[column.name] = cell.value, cell.ref
        elif column.defaultable and column.name in settings and column.name not in SECTOR_COLUMNS:
            values[column.name], refs[column.name] = (
                settings[column.name].value,
                settings[column.name].ref,
            )
        else:
            refs[column.name] = row.ref(column.name)

    own_sectors = [row.get(name) for name in SECTOR_COLUMNS if row.get(name)]
    if own_sectors:
        sectors = own_sectors
        refs["sectors"] = row.ref("sector_1")
    else:
        sectors = [settings[name].value for name in SECTOR_COLUMNS if name in settings]
        first = next((settings[name].ref for name in SECTOR_COLUMNS if name in settings), None)
        refs["sectors"] = first or row.ref("sector_1")

    key = values.get("key", "")
    if not key:
        problems.append(error(row.ref("key"), "every dataset needs a key"))
        return None, problems
    if not KEBAB.match(key) or len(key) > MAX_KEY_CHARS:
        message = "keys are kebab-case (lowercase words joined by '-'), at most 80 characters"
        problems.append(error(refs["key"], message))
        return None, problems

    for column in DATASETS.columns:
        if column.required and column.name not in SECTOR_COLUMNS and not values.get(column.name):
            hint = " (or set a default in the batch sheet)" if column.defaultable else ""
            problems.append(error(refs[column.name], f"{column.name} is required{hint}"))
    if not sectors:
        hint = "choose at least one sector in sector_1 (or set a default in the batch sheet)"
        problems.append(error(refs["sectors"], hint))

    files_expected: int | None = None
    if values.get("files_expected"):
        try:
            files_expected = int(values["files_expected"])
        except ValueError:
            problems.append(error(refs["files_expected"], "a whole number of files"))
        if files_expected is not None and files_expected < 0:
            problems.append(error(refs["files_expected"], "a whole number of files"))
            files_expected = None

    for name in ("coverage_start", "coverage_end"):
        if values.get(name):
            try:
                parse_canonical(values[name])
            except PeriodError:
                problems.append(error(refs[name], f"'{values[name]}' is not a period: {_help()}"))
                values.pop(name)

    dataset = DatasetRow(
        key=key,
        title=values.get("title", ""),
        summary=" ".join(values.get("summary", "").split()),
        method=values.get("method") or None,
        caveats=[line.strip() for line in values.get("caveats", "").splitlines() if line.strip()],
        publisher=values.get("publisher") or None,
        source_website=values.get("source_website", ""),
        license=values.get("license", ""),
        sectors=sectors,
        geographies=split_list(values.get("geographies", "")),
        tags=split_list(values.get("tags", "")),
        smallest_unit=values.get("smallest_unit") or None,
        districts=split_list(values.get("districts", "")),
        frequency=values.get("frequency") or None,
        coverage_start=values.get("coverage_start") or None,
        coverage_end=values.get("coverage_end") or None,
        time_step=values.get("time_step") or None,
        languages=split_list(values.get("languages", "")),
        date_of_creation=values.get("date_of_creation") or None,
        resource_name=values.get("resource_name", ""),
        folder=values.get("folder") or None,
        files_expected=files_expected,
        refs=refs,
    )
    return dataset, problems


def _file(
    row: RawRow, datasets: dict[str, DatasetRow], data_folder: Path
) -> tuple[FileRow | None, list[Problem]]:
    problems: list[Problem] = []
    key, file, period, part = row.get("dataset_key"), row.get("file"), row.get("period"), None
    refs = {name: row.ref(name) for name in ("dataset_key", "file", "period", "part", "source_url")}
    if not key:
        problems.append(error(refs["dataset_key"], "which dataset is this file for?"))
    elif key not in datasets:
        problems.append(error(refs["dataset_key"], f"no dataset with the key '{key}'"))
    if not file:
        problems.append(error(refs["file"], "the file's path is missing"))
    if not period:
        problems.append(error(refs["period"], f"the period is missing: {_help()}"))
    else:
        try:
            parse_canonical(period)
        except PeriodError:
            problems.append(error(refs["period"], f"'{period}' is not a period: {_help()}"))
    if row.get("part"):
        part = row.get("part")
        if not KEBAB.match(part) or len(part) > MAX_PART_CHARS:
            message = "parts are kebab-case (lowercase words joined by '-'), at most 60 characters"
            problems.append(error(refs["part"], message))
    if problems:
        return None, problems
    dataset = datasets[key]
    return (
        FileRow(
            dataset_key=key,
            file=file,
            path=(data_folder / Path(file).expanduser()).resolve(),
            period=period,
            part=part,
            source_url=row.get("source_url") or dataset.source_website,
            refs=refs,
        ),
        problems,
    )


def _column(row: RawRow, datasets: dict[str, DatasetRow]) -> tuple[ColumnRow | None, list[Problem]]:
    problems: list[Problem] = []
    names = (
        "dataset_key", "name", "description", "type", "unit", "allowed_values", "key", "notes",
        "from", "until",
    )  # fmt: skip
    refs = {name: row.ref(name) for name in names}
    key, name = row.get("dataset_key"), row.get("name")
    if not key:
        problems.append(error(refs["dataset_key"], "which dataset has this column?"))
    elif key not in datasets:
        problems.append(error(refs["dataset_key"], f"no dataset with the key '{key}'"))
    if not name:
        problems.append(error(refs["name"], "write the column's name exactly as in the file"))
    column_type = row.get("type").lower()
    if column_type and column_type not in COLUMN_TYPES:
        problems.append(error(refs["type"], f"'{column_type}' is not one of the dropdown's types"))
    flag = row.get("key").lower()
    if flag not in YES | NO:
        problems.append(error(refs["key"], "write yes or no"))
    periods: dict[str, str | None] = {}
    for bound in ("from", "until"):
        value = row.get(bound) or None
        if value:
            try:
                parse_canonical(value)
            except PeriodError:
                problems.append(error(refs[bound], f"'{value}' is not a period: {_help()}"))
        periods[bound] = value
    if (
        not problems
        and periods["from"]
        and periods["until"]
        and parse_canonical(periods["from"]).start > parse_canonical(periods["until"]).end
    ):
        problems.append(error(refs["from"], "is after until"))
    if problems:
        return None, problems
    return (
        ColumnRow(
            dataset_key=key,
            name=name,
            description=row.get("description"),
            type=column_type,
            unit=row.get("unit") or None,
            allowed_values=row.get("allowed_values") or None,
            key=flag in YES,
            notes=row.get("notes") or None,
            first_period=periods["from"],
            last_period=periods["until"],
            refs=refs,
        ),
        problems,
    )


def _help() -> str:
    return PERIOD_HELP
