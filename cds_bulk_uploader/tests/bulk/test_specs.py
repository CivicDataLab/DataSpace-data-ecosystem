"""What the workbook becomes: the specs the uploader plans and sends from."""

from pathlib import Path

from cds_uploader.dryrun import describe_operations
from cds_uploader.mapper import plan_dataset
from cds_uploader.state import DatasetState
from tests.bulk.helpers import Batch, check, messages


def test_the_dataset_spec(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["date_of_creation"] = "2024-03-05"
    result = check(batch.write(tmp_path))
    assert result.ok, messages(result)
    spec = result.specs[0]
    assert spec.scraper_id == "test-project"
    assert spec.organization == "civicdatalab"
    assert spec.access_type == "PUBLIC"
    assert spec.license == "CC_BY_4_0_ATTRIBUTION"
    assert [s.name for s in spec.sectors] == ["Environment"]
    assert [g.name for g in spec.geographies] == ["Kerala"]
    assert spec.tags == ["rainfall", "monsoon", "weather"]
    assert {(m.label, m.id, m.value) for m in spec.metadata} == {
        ("Source Website", "1", "https://example.org/rainfall/"),
        ("Date of Creation of Dataset", "2", "2024-03-05"),
        ("Source identifier", "3", "dataspace-bulk/test-project/rainfall"),
    }
    assert spec.description.startswith("<p>Annual rainfall in millimetres")
    assert len(spec.description) <= 1000
    assert [(c.name, c.text) for c in spec.columns] == [
        ("district", "The district."),
        ("rainfall_mm", "Rainfall in the year. Unit: mm."),
    ]
    assert [d.file_name for d in spec.dictionaries] == ["rainfall_dictionary.csv"]


def test_only_described_columns_are_sent(tmp_path: Path) -> None:
    batch = Batch()
    batch.columns[1]["description"] = None
    result = check(batch.write(tmp_path))
    assert [c.name for c in result.specs[0].columns] == ["district"]


def test_a_new_dataset_plan(tmp_path: Path) -> None:
    result = check(Batch().write(tmp_path))
    spec = result.specs[0]
    plan = plan_dataset(spec, result.file_specs, DatasetState.new())
    ops = describe_operations(plan.operations)
    assert [op["operation"] for op in ops] == [
        "addDataset", "updateDataset", "addUpdateDatasetMetadata",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
    ]  # fmt: skip
    uploads = [op["purpose"] for op in ops if op["operation"] == "createFileResources"]
    assert uploads == [
        "Upload rainfall_2022.csv as a new resource",
        "Upload rainfall_2023.csv as a new resource",
        "Upload rainfall_dictionary.csv, the data dictionary, as a new resource",
    ]
    assert not any(op["operation"] == "publishDataset" for op in ops)


def test_errors_mean_no_specs(tmp_path: Path) -> None:
    batch = Batch()
    batch.datasets[0]["license"] = "NOT_A_LICENCE"
    result = check(batch.write(tmp_path))
    assert not result.ok
    assert result.specs == []
    assert result.file_specs == []
