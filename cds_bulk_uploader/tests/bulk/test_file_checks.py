"""Each file is checked the way DataSpace will see it, before anything is planned."""

import hashlib
from pathlib import Path

from openpyxl import Workbook

from tests.bulk.helpers import Batch, check, messages


def first_file(folder: Path) -> Path:
    return folder / "data" / "rainfall" / "2022.csv"


def test_a_missing_file(tmp_path: Path) -> None:
    batch = Batch()
    batch.files[0]["file"] = "rainfall/2021.csv"
    found = messages(check(batch.write(tmp_path)), "error")
    assert any(m.startswith("files!B2: no such file:") for m in found)


def test_an_empty_file(tmp_path: Path) -> None:
    path = Batch().write(tmp_path)
    first_file(tmp_path).write_text("")
    assert "files!B2: the file is empty" in messages(check(path), "error")


def test_an_html_error_page_saved_as_csv(tmp_path: Path) -> None:
    path = Batch().write(tmp_path)
    first_file(tmp_path).write_text("<!DOCTYPE html><html><body>Not found</body></html>\n")
    found = messages(check(path), "error")
    assert any(m.startswith("files!B2:") for m in found), found


def test_a_csv_named_as_xlsx(tmp_path: Path) -> None:
    batch = Batch()
    batch.tables["rainfall/2022.xlsx"] = batch.tables.pop("rainfall/2022.csv")
    batch.files[0]["file"] = "rainfall/2022.xlsx"
    found = messages(check(batch.write(tmp_path)), "error")
    assert any(m.startswith("files!B2:") for m in found), found


def test_a_format_dataspace_does_not_take(tmp_path: Path) -> None:
    batch = Batch()
    batch.tables["rainfall/2022.txt"] = batch.tables.pop("rainfall/2022.csv")
    batch.files[0]["file"] = "rainfall/2022.txt"
    found = messages(check(batch.write(tmp_path)), "error")
    assert any(m.startswith("files!B2:") for m in found), found


def test_an_xlsx_table_is_checked_and_its_columns_read(tmp_path: Path) -> None:
    batch = Batch()
    del batch.tables["rainfall/2022.csv"]
    batch.files[0]["file"] = "rainfall/2022.xlsx"
    path = batch.write(tmp_path)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["district", "rainfall_mm"])
    sheet.append(["Alappuzha", 2810.5])
    book.save(tmp_path / "data" / "rainfall" / "2022.xlsx")
    result = check(path)
    assert result.ok, messages(result)
    assert {f.format for f in result.file_specs} == {"XLSX", "CSV"}


def test_a_file_over_the_limit_is_held_with_a_warning(tmp_path: Path) -> None:
    batch = Batch()
    batch.tables["rainfall/2022.csv"] = [["district", "rainfall_mm"]] + [
        ["Alappuzha", "2810.5"]
    ] * 70_000
    result = check(batch.write(tmp_path), max_upload_mb=1)
    assert result.ok, messages(result, "error")
    assert any("over the 1 MB upload limit" in m for m in messages(result, "warning"))
    assert [f.held for f in result.files] == [True, False]


def test_columns_are_compared_with_the_columns_sheet(tmp_path: Path) -> None:
    batch = Batch()
    batch.tables["rainfall/2023.csv"] = [["district", "rainfall_mm", "station"], ["A", "1", "x"]]
    batch.columns.append({"dataset_key": "rainfall", "name": "elevation", "description": "m."})
    found = messages(check(batch.write(tmp_path)), "warning")
    assert any("'station'" in m for m in found), found
    assert any("'elevation'" in m for m in found), found


def test_the_fingerprint_and_size_are_the_file_bytes(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    data = first_file(tmp_path).read_bytes()
    spec = result.file_specs[0]
    assert spec.sha256 == hashlib.sha256(data).hexdigest()
    assert spec.size == len(data)
    assert spec.path == first_file(tmp_path).resolve()
    assert spec.file_name == "rainfall_2022.csv"
