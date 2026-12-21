"""Defaults from the batch sheet, and the shape of datasets, files and columns."""

from pathlib import Path

from tests.bulk.helpers import Batch, check, messages


def test_a_blank_cell_takes_the_batch_default(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    assert result.batch is not None
    dataset = result.batch.datasets[0]
    assert dataset.license == "CC_BY_4_0_ATTRIBUTION"
    assert dataset.sectors == ["Environment"]
    assert dataset.geographies == ["Kerala"]
    assert dataset.ref("license") == "batch!B6"  # where the default was written


def test_a_dataset_list_replaces_the_default_list(tmp_path: Path) -> None:
    batch = Batch()
    batch.settings["sector_2"] = "Agriculture"
    batch.datasets[0].update(sector_1="Health", geographies="Kerala; Bihar")
    result = check(batch.write(tmp_path))
    assert result.batch is not None
    dataset = result.batch.datasets[0]
    assert dataset.sectors == ["Health"]
    assert dataset.geographies == ["Kerala", "Bihar"]


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets.append(dict(batch.datasets[0]))  # the same key again
    batch.datasets.append({"key": "Not Kebab", "title": "x"})
    batch.files += [
        {"dataset_key": "nope", "file": "rainfall/2022.csv", "period": "2022"},
        {"dataset_key": "rainfall", "file": "rainfall/2022.csv", "period": "2022"},
        {"dataset_key": "rainfall", "file": "rainfall/2022.csv", "period": "22-23"},
        {"dataset_key": "rainfall", "file": "rainfall/2022.csv", "period": "2021", "part": "A B"},
    ]
    result = check(batch.write(tmp_path))
    found = messages(result, "error")
    assert "datasets!A3: key also used at datasets!A2" in found
    assert any(m.startswith("datasets!A4: keys are kebab-case") for m in found)
    assert "files!A4: no dataset with the key 'nope'" in found
    assert any(
        m.startswith("files!C5: rainfall already has a file for this period at files!B2")
        for m in found
    )
    assert any(m.startswith("files!C6: '22-23' is not a period") for m in found)
    assert any(m.startswith("files!D7: parts are kebab-case") for m in found)


def test_required_dataset_values(tmp_path: Path) -> None:
    batch = Batch()
    del batch.settings["license"]
    del batch.settings["sector_1"]
    batch.datasets[0]["title"] = None
    result = check(batch.write(tmp_path))
    found = messages(result, "error")
    assert "datasets!B2: title is required" in found
    assert "datasets!H2: license is required (or set a default in the batch sheet)" in found
    assert any(m.startswith("datasets!I2: choose at least one sector") for m in found)


def test_files_expected_and_a_dataset_without_files(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["files_expected"] = 3
    other = dict(batch.datasets[0], key="empty", title="Another table", files_expected=None)
    batch.datasets.append(other)
    result = check(batch.write(tmp_path))
    found = messages(result, "error")
    assert "datasets!X2: 3 files expected, but the files sheet lists 2" in found
    assert "datasets!A3: no files listed for this dataset in the files sheet" in found


def test_parts_split_one_period_into_several_files(tmp_path: Path) -> None:
    batch = Batch()
    for row in batch.files:
        row["period"] = "2024"
    batch.files[0]["part"] = "north"
    batch.files[1]["part"] = "south"
    batch.datasets[0]["resource_name"] = "Rainfall, {part}, {period}"
    result = check(batch.write(tmp_path))
    assert result.ok, messages(result)
    assert sorted(f.file_name for f in result.file_specs) == [
        "rainfall_2024_north.csv",
        "rainfall_2024_south.csv",
    ]


def test_column_rows_are_checked(tmp_path: Path) -> None:
    batch = Batch()
    batch.columns[0]["key"] = "maybe"
    batch.columns[1]["type"] = "float"
    batch.columns += [{"dataset_key": "rainfall", "name": "station"}] * 2
    result = check(batch.write(tmp_path))
    found = messages(result, "error")
    assert "columns!G2: write yes or no" in found
    assert any(m.startswith("columns!D3: 'float' is not one of") for m in found)
    assert "columns!B5: 'station' is already described at columns!B4" in found


def test_the_project_must_be_kebab_case(tmp_path: Path) -> None:
    batch = Batch()
    batch.settings["project"] = "My Project"
    result = check(batch.write(tmp_path))
    assert "batch!B2: the project must be kebab-case, such as 'kerala-rain'" in messages(result)


def test_a_workbook_with_no_datasets(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets, batch.files, batch.columns = [], [], []
    result = check(batch.write(tmp_path))
    assert "datasets: no datasets yet: write one row per dataset" in messages(result, "error")
