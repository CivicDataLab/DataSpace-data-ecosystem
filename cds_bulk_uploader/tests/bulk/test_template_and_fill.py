"""The blank workbook, and the helpers that fill in its files and columns sheets."""

import os
from pathlib import Path

import pytest
from openpyxl import load_workbook

from cds_bulk import fill
from cds_bulk.sheet_schema import DATASETS, FILES, reference_table
from cds_bulk.staging import StagingError, staged
from cds_bulk.template import write_template
from cds_bulk.workbook import read_workbook
from tests.bulk.helpers import REFERENCE, Batch, check, messages, write_csv
from tests.conftest import PROJECT_ROOT


def test_the_template_reads_back_with_no_rows(tmp_path: Path) -> None:
    path = tmp_path / "t.xlsx"
    write_template(path, REFERENCE)
    raw, problems = read_workbook(path)
    assert raw is not None
    assert problems == []
    assert raw.rows["datasets"] == [] and raw.rows["files"] == []


def test_the_template_keeps_periods_as_text_and_offers_dropdowns(tmp_path: Path) -> None:
    path = tmp_path / "t.xlsx"
    write_template(path, REFERENCE)
    book = load_workbook(path)
    assert book.sheetnames[:2] == ["README", "batch"]
    assert book["lists"].sheet_state == "hidden"
    files = book["files"]
    period = FILES.names.index("period") + 1
    assert files.cell(2, period).number_format == "@"
    datasets = book["datasets"]
    assert [c.value for c in datasets[1]] == DATASETS.names
    covered = " ".join(str(v.sqref) for v in datasets.data_validations.dataValidation)
    license_letter = "H"
    assert f"{license_letter}2:{license_letter}1001" in covered
    tags_letter = "M"  # several values per cell: no dropdown
    assert f"{tags_letter}2:" not in covered
    sectors = [c.value for c in book["lists"]["A"][1:] if c.value]
    assert sectors == sorted(s.name for s in REFERENCE.sectors)


def test_a_period_typed_into_the_template_stays_text(tmp_path: Path) -> None:
    path = tmp_path / "t.xlsx"
    write_template(path, REFERENCE)
    book = load_workbook(path)
    ws = book["files"]
    ws["A2"], ws["B2"], ws["C2"] = "rainfall", "a.csv", "2024-01"
    book.save(path)
    raw, _ = read_workbook(path)
    assert raw is not None
    assert raw.rows["files"][0].get("period") == "2024-01"


def test_the_guide_lists_every_column() -> None:
    guide = (PROJECT_ROOT / "docs" / "filling-the-sheet.md").read_text(encoding="utf-8")
    start, end = "<!-- columns:start -->", "<!-- columns:end -->"
    assert start in guide and end in guide, "docs/filling-the-sheet.md lost its table markers"
    table = guide.split(start)[1].split(end)[0].strip()
    assert table == reference_table().strip(), (
        "docs/filling-the-sheet.md is out of date: run "
        "`uv run python -m cds_bulk.sheet_schema` and paste the table between the markers"
    )


def scan_batch(tmp_path: Path) -> Path:
    batch = Batch()
    batch.datasets[0]["folder"] = "rainfall"
    batch.files = [batch.files[0]]
    path = batch.write(tmp_path)
    write_csv(tmp_path / "data" / "rainfall" / "rainfall_2024.csv", [["district"], ["A"]])
    write_csv(tmp_path / "data" / "rainfall" / "notes 2023 and 2024.csv", [["district"], ["A"]])
    (tmp_path / "data" / "rainfall" / "readme.txt").write_text("not a table")
    return path


def test_scan_adds_the_files_not_listed_yet(tmp_path: Path) -> None:
    path = scan_batch(tmp_path)
    result = fill.scan(path)
    assert (result.added, result.without_period, result.datasets) == (3, 1, 1)
    assert (tmp_path / "batch.xlsx.bak").is_file()
    raw, _ = read_workbook(path)
    assert raw is not None
    rows = [(r.get("file"), r.get("period")) for r in raw.rows["files"]]
    assert rows == [
        ("rainfall/2022.csv", "2022"),  # was listed already
        ("rainfall/2023.csv", "2023"),
        ("rainfall/notes 2023 and 2024.csv", ""),  # two periods: left for a person
        ("rainfall/rainfall_2024.csv", "2024"),
    ]
    assert fill.scan(path).added == 0  # nothing new the second time


def test_columns_adds_the_columns_not_described_yet(tmp_path: Path) -> None:
    batch = Batch()
    batch.tables["rainfall/2023.csv"] = [["district", "rainfall_mm", "station"], ["A", "1", "s"]]
    batch.columns = [batch.columns[0]]
    path = batch.write(tmp_path)
    result = fill.columns(path)
    assert (result.added, result.datasets) == (2, 1)
    raw, _ = read_workbook(path)
    assert raw is not None
    assert [r.get("name") for r in raw.rows["columns"]] == ["district", "rainfall_mm", "station"]
    assert fill.columns(path).added == 0
    assert check(path).ok, messages(check(path))


def test_the_fill_helpers_need_xlsx(tmp_path: Path) -> None:
    with pytest.raises(fill.FillError, match=r"save the workbook as \.xlsx"):
        fill.scan(tmp_path / "batch.ods")


def test_staging_links_under_the_upload_name_and_cleans_up(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    folder = tmp_path / "staged"
    with staged(result.file_specs, folder) as ready:
        assert [f.path.name for f in ready] == ["rainfall_2022.csv", "rainfall_2023.csv"]
        pairs = zip(ready, result.file_specs, strict=True)
        assert all(new.path.read_bytes() == old.path.read_bytes() for new, old in pairs)
    assert list(folder.iterdir()) == []
    assert all(f.path.is_file() for f in result.file_specs)  # the originals stay


def test_staging_copies_when_it_cannot_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = check(Batch().write(tmp_path))

    def no_links(*_: object) -> None:
        raise OSError("cross-device link")

    monkeypatch.setattr(os, "link", no_links)
    with staged(result.file_specs, tmp_path / "staged") as ready:
        assert all(f.path.is_file() for f in ready)


def test_staging_refuses_a_file_changed_since_the_check(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    result.file_specs[0].path.write_text("district,rainfall_mm\nX,1\n")
    with (
        pytest.raises(StagingError, match="changed after it was checked"),
        staged(result.file_specs, tmp_path / "staged"),
    ):
        pass
    assert list((tmp_path / "staged").iterdir()) == []
