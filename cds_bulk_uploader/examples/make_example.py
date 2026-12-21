"""
Writes examples/example-batch.xlsx and its small data files: a filled-in workbook to copy from,
and the batch the first live test uploads (to a test DataSpace, never production).

Everything in it is made-up test data, and says so in its titles and summaries.

    uv run python examples/make_example.py
"""

import csv
from pathlib import Path

from openpyxl import load_workbook

from cds_bulk.paths import REFERENCE_FILE
from cds_bulk.template import write_template
from cds_bulk.workbook import header_key
from cds_runner.reference import load_reference

HERE = Path(__file__).resolve().parent
WORKBOOK = HERE / "example-batch.xlsx"
DATA = HERE / "data"

BATCH = {
    "project": "cds-bulk-example",
    "data_folder": "data",
    "publisher": "Example publisher (made-up test data)",
    "source_website": "https://example.org/cds-bulk/",
    "license": "CC_BY_4_0_ATTRIBUTION",
    "sector_1": "Climate Action",
    "geographies": "Kerala",
    "frequency": "annual",
    "smallest_unit": "district",
}

DATASETS = [
    {
        "key": "example-rainfall-district",
        "title": "Example rainfall by district (test data)",
        "summary": (
            "Made-up annual rainfall in millimetres for three districts of Kerala, used to test "
            "the cds-bulk uploader. Not real measurements."
        ),
        "caveats": "Every value is invented for testing; do not use it.",
        "tags": "rainfall; automated-test; test data",
        "coverage_start": "2022",
        "resource_name": "Example rainfall by district, {period}",
        "folder": "rainfall",
        "files_expected": "2",
    },
    {
        "key": "example-water-tests-state",
        "title": "Example water test counts by state (test data)",
        "summary": (
            "Made-up counts of drinking water samples tested in one year, one file per state, "
            "used to test the cds-bulk uploader with file parts. Not real figures."
        ),
        "geographies": "Kerala; Bihar",
        "smallest_unit": "state",
        "frequency": "not updated",
        "coverage_start": "2024",
        "coverage_end": "2024",
        "tags": "drinking water; automated-test; test data",
        "resource_name": "Example water tests, {part}, {period}",
    },
]

FILES = [
    {"dataset_key": "example-rainfall-district", "file": "rainfall/rainfall_2022.csv",
     "period": "2022"},
    {"dataset_key": "example-rainfall-district", "file": "rainfall/rainfall_2023.csv",
     "period": "2023"},
    {"dataset_key": "example-water-tests-state", "file": "water/kerala.csv", "period": "2024",
     "part": "kerala"},
    {"dataset_key": "example-water-tests-state", "file": "water/bihar.csv", "period": "2024",
     "part": "bihar"},
]  # fmt: skip

COLUMNS = [
    {"dataset_key": "example-rainfall-district", "name": "district",
     "description": "The district the reading is for.", "type": "text", "key": "yes"},
    {"dataset_key": "example-rainfall-district", "name": "year",
     "description": "The calendar year.", "type": "integer", "key": "yes"},
    {"dataset_key": "example-rainfall-district", "name": "rainfall_mm",
     "description": "Total rainfall in the year (made up).", "type": "decimal", "unit": "mm",
     "key": "no"},
    {"dataset_key": "example-water-tests-state", "name": "state",
     "description": "The state the samples were taken in.", "type": "text", "key": "yes"},
    {"dataset_key": "example-water-tests-state", "name": "samples_tested",
     "description": "Drinking water samples tested in the year (made up).", "type": "integer",
     "key": "no"},
]  # fmt: skip

DATA_FILES = {
    "rainfall/rainfall_2022.csv": [
        ["district", "year", "rainfall_mm"],
        ["Alappuzha", "2022", "2810.5"],
        ["Ernakulam", "2022", "3015.0"],
        ["Kozhikode", "2022", "3290.2"],
    ],
    "rainfall/rainfall_2023.csv": [
        ["district", "year", "rainfall_mm"],
        ["Alappuzha", "2023", "2654.1"],
        ["Ernakulam", "2023", "2899.7"],
        ["Kozhikode", "2023", "3102.4"],
    ],
    "water/kerala.csv": [["state", "samples_tested"], ["Kerala", "1200"]],
    "water/bihar.csv": [["state", "samples_tested"], ["Bihar", "1850"]],
}


def main() -> None:
    for name, rows in DATA_FILES.items():
        path = DATA / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            csv.writer(handle, lineterminator="\n").writerows(rows)

    write_template(WORKBOOK, load_reference(REFERENCE_FILE))
    book = load_workbook(WORKBOOK)
    batch = book["batch"]
    for row in batch.iter_rows(min_row=2):
        name = header_key(row[0].value)
        if name in BATCH:
            row[1].value = BATCH[name]
    for sheet, rows in (("datasets", DATASETS), ("files", FILES), ("columns", COLUMNS)):
        ws = book[sheet]
        positions = {header_key(cell.value): cell.column for cell in ws[1]}
        for number, values in enumerate(rows, start=2):
            for name, value in values.items():
                ws.cell(number, positions[name], value)
    book.save(WORKBOOK)
    print(f"wrote {WORKBOOK.relative_to(HERE.parent)} and {len(DATA_FILES)} data files")  # noqa: T201


if __name__ == "__main__":
    main()
