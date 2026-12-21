"""
A small batch to test with: two tables of made-up rainfall, written into a workbook the way a
person fills one in. Each test changes only what it is about.
"""

import csv
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from cds_bulk.pipeline import CheckedWorkbook, check_workbook
from cds_bulk.policy import Policy, load_policy
from cds_bulk.sheet_schema import COLUMNS, DATASETS, FILES
from cds_runner.reference import Reference, load_reference
from tests.conftest import EXAMPLE_REFERENCE, PROJECT_ROOT
from tests.uploader import fake_dataspace

POLICY = load_policy(PROJECT_ROOT / "dataspace" / "policy.yaml")
REFERENCE = load_reference(EXAMPLE_REFERENCE)
MB = 1024 * 1024

Value = str | int | float | object

SETTINGS: dict[str, Value] = {
    "project": "test-project",
    "data_folder": "data",
    "publisher": "Example Department",
    "source_website": "https://example.org/rainfall/",
    "license": "CC_BY_4_0_ATTRIBUTION",
    "sector_1": "Environment",
    "geographies": "Kerala",
    "frequency": "annual",
    "smallest_unit": "district",
}

RAINFALL: dict[str, Value] = {
    "key": "rainfall",
    "title": "Rainfall by district",
    "summary": "Annual rainfall in millimetres for each district of Kerala, made up for tests.",
    "tags": "rainfall; monsoon; weather",
    "coverage_start": "2022",
    "resource_name": "Rainfall by district, {period}",
}

TABLES: dict[str, list[list[str]]] = {
    "rainfall/2022.csv": [["district", "rainfall_mm"], ["Alappuzha", "2810.5"]],
    "rainfall/2023.csv": [["district", "rainfall_mm"], ["Alappuzha", "2654.1"]],
}

FILE_ROWS: list[dict[str, Value]] = [
    {"dataset_key": "rainfall", "file": "rainfall/2022.csv", "period": "2022"},
    {"dataset_key": "rainfall", "file": "rainfall/2023.csv", "period": "2023"},
]

COLUMN_ROWS: list[dict[str, Value]] = [
    {"dataset_key": "rainfall", "name": "district", "description": "The district.",
     "type": "text", "key": "yes"},
    {"dataset_key": "rainfall", "name": "rainfall_mm", "description": "Rainfall in the year.",
     "type": "decimal", "unit": "mm"},
]  # fmt: skip


@dataclass
class Batch:
    """What goes into the workbook; tests change a copy."""

    settings: dict[str, Value] = field(default_factory=lambda: dict(SETTINGS))
    datasets: list[dict[str, Value]] = field(default_factory=lambda: [dict(RAINFALL)])
    files: list[dict[str, Value]] = field(default_factory=lambda: [dict(r) for r in FILE_ROWS])
    columns: list[dict[str, Value]] = field(default_factory=lambda: [dict(r) for r in COLUMN_ROWS])
    tables: dict[str, list[list[str]]] = field(default_factory=lambda: dict(TABLES))

    def write(self, folder: Path, name: str = "batch.xlsx") -> Path:
        for relative, rows in self.tables.items():
            write_csv(folder / "data" / relative, rows)
        path = folder / name
        write_workbook(path, self.settings, self.datasets, self.files, self.columns)
        return path


def write_csv(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)


def write_workbook(
    path: Path,
    settings: Mapping[str, Value],
    datasets: list[dict[str, Value]],
    files: list[dict[str, Value]],
    columns: list[dict[str, Value]] | None,
) -> None:
    book = Workbook()
    batch = book.active
    assert batch is not None
    batch.title = "batch"
    batch.append(["setting", "value"])
    for name, value in settings.items():
        batch.append([name, value])
    tables = [(DATASETS.name, DATASETS.names, datasets), (FILES.name, FILES.names, files)]
    if columns is not None:
        tables.append((COLUMNS.name, COLUMNS.names, columns))
    for sheet, names, rows in tables:
        ws = book.create_sheet(sheet)
        ws.append(names)
        for row in rows:
            ws.append([row.get(name) for name in names])
    book.save(path)


def check(path: Path, max_upload_mb: int = 50) -> CheckedWorkbook:
    return check_workbook(path, REFERENCE, POLICY, max_upload_mb * MB)


def messages(result: CheckedWorkbook, level: str | None = None) -> list[str]:
    return [str(p) for p in result.problems if level is None or p.level == level]


def reference() -> Reference:
    return REFERENCE


def policy() -> Policy:
    return POLICY


def two_datasets() -> Batch:
    """The test batch with a second, monthly dataset."""
    batch = Batch()
    batch.datasets.append(
        dict(
            batch.datasets[0], key="rainfall-monthly", title="Monthly rainfall by district",
            frequency="monthly", coverage_start="2024-01",
            resource_name="Monthly rainfall by district, {period}",
        )
    )  # fmt: skip
    batch.files.append(
        {"dataset_key": "rainfall-monthly", "file": "monthly/2024-01.csv", "period": "2024-01"}
    )
    batch.tables["monthly/2024-01.csv"] = [["district", "rainfall_mm"], ["Alappuzha", "12.0"]]
    batch.columns += [dict(row, dataset_key="rainfall-monthly") for row in batch.columns]
    return batch


NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
LABELS = {"1": "Source Website", "2": "Date of Creation of Dataset", "3": "Source identifier"}


class FakeDataSpace(fake_dataspace.FakeDataSpace):
    """
    The uploader's in-memory DataSpace (tests/uploader/fake_dataspace.py, copied unchanged),
    naming the metadata items of the example reference, and answering the organisation listing
    with each dataset's title, as cds-bulk's listing asks.
    """

    def __init__(self, now: Callable[[], datetime] = lambda: NOW) -> None:
        super().__init__(now=now)
        fake_dataspace.add_listing(self, LABELS)

    def _OrganizationDatasets(
        self, _input: Any, variables: dict[str, Any], organization: str | None, _file: Any
    ) -> dict[str, Any]:
        answer = super()._OrganizationDatasets(_input, variables, organization, _file)
        for item in answer["datasets"]:
            item["title"] = self.datasets[item["id"]].title
        return answer

    def made_by_hand(self, title: str, status: str = "PUBLISHED") -> str:
        """A dataset someone made on DataSpace's website: no Source identifier."""
        dataset_id = f"d-hand-{len(self.datasets) + 1}"
        self.datasets[dataset_id] = fake_dataspace.FakeDataset(
            dataset_id, "civicdatalab", title, NOW.isoformat(), status=status
        )
        return dataset_id

    def titled(self, title: str) -> fake_dataspace.FakeDataset:
        return next(d for d in self.datasets.values() if d.title == title)

    def publishing_calls(self) -> list[str]:
        return [c for c in self.calls if c in ("PublishDataset", "UnPublishDataset")]
