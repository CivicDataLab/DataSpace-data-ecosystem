"""Reading the workbook: what Excel does to values, and where each problem is reported."""

from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook

from cds_bulk.workbook import read_workbook
from tests.bulk.helpers import Batch, check, messages


def test_the_test_batch_is_clean(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    assert result.ok
    assert result.problems == []
    assert [spec.key for spec in result.specs] == ["rainfall"]


def test_a_period_excel_turned_into_a_date_is_one_error_at_its_cell(tmp_path: Path) -> None:
    batch = Batch()
    batch.files[0]["period"] = date(2024, 1, 1)
    result = check(batch.write(tmp_path))
    assert not result.ok
    found = [m for m in messages(result) if m.startswith("files!C2")]
    assert len(found) == 1
    assert "Excel turned this into the date 2024-01-01; format the column as Text" in found[0]


def test_a_year_excel_stored_as_a_number_reads_as_the_year(tmp_path: Path) -> None:
    batch = Batch()
    batch.files[0]["period"] = 2022
    batch.files[1]["period"] = 2023.0
    result = check(batch.write(tmp_path))
    assert result.ok, messages(result)
    assert [f.period for f in result.file_specs] == ["2022", "2023"]


def test_a_fraction_in_a_text_column_is_an_error(tmp_path: Path) -> None:
    batch = Batch()
    batch.files[0]["period"] = 2022.5
    result = check(batch.write(tmp_path))
    assert any("files!C2: Excel stored this as the number 2022.5" in m for m in messages(result))


def test_date_of_creation_accepts_a_real_date(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["date_of_creation"] = datetime(2024, 3, 5)
    result = check(batch.write(tmp_path))
    assert result.ok, messages(result)
    values = {entry.label: entry.value for entry in result.specs[0].metadata}
    assert values["Date of Creation of Dataset"] == "2024-03-05"


def test_headers_match_whatever_their_case_and_a_required_marker(tmp_path: Path) -> None:
    path = Batch().write(tmp_path)
    book = Workbook()
    ws = book.active
    assert ws is not None
    ws.title = "Batch"
    ws.append(["Setting", "Value"])
    ws.append(["Project*", "x"])
    book.create_sheet("Datasets").append(["Key*", "Dataset Key", "Not a column"])
    book.create_sheet("Files").append(["dataset_key", "file", "period"])
    book.save(path)
    raw, problems = read_workbook(path)
    assert raw is not None
    assert raw.settings["project"].value == "x"
    texts = [str(p) for p in problems]
    assert "datasets!C1: 'Not a column' is not a column cds-bulk reads; ignored" in texts
    assert "datasets: no 'title' column in the header row" in texts


def test_a_missing_sheet_is_an_error_and_the_columns_sheet_is_optional(tmp_path: Path) -> None:
    path = tmp_path / "b.xlsx"
    book = Workbook()
    ws = book.active
    assert ws is not None
    ws.title = "batch"
    book.save(path)
    _, problems = read_workbook(path)
    texts = [str(p) for p in problems]
    assert "datasets: the workbook has no 'datasets' sheet" in texts
    assert "files: the workbook has no 'files' sheet" in texts
    assert not any("columns" in t for t in texts)


def test_a_file_that_is_not_a_workbook(tmp_path: Path) -> None:
    path = tmp_path / "batch.csv"
    path.write_text("a,b\n")
    raw, problems = read_workbook(path)
    assert raw is None
    assert "not a workbook cds-bulk can read" in str(problems[0])


def test_caveats_keep_their_lines_and_other_cells_are_joined(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["caveats"] = "First caveat.\nSecond caveat."
    batch.datasets[0]["summary"] = str(batch.datasets[0]["summary"]).replace(" for", "\nfor")
    result = check(batch.write(tmp_path))
    assert result.batch is not None
    dataset = result.batch.datasets[0]
    assert dataset.caveats == ["First caveat.", "Second caveat."]
    assert "\n" not in dataset.summary
