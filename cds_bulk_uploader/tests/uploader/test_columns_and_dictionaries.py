"""
Column descriptions and data dictionaries: what the mapper plans for them, and what reaches
an in-memory DataSpace — once, whatever crashes on the way.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cds_uploader.dryrun import describe_operations
from cds_uploader.graphql import UnsureWriteError
from cds_uploader.mapper import plan_dataset
from cds_uploader.pacing import MemoryCallLog, UploadPacer
from cds_uploader.specs import DatasetSpec, FileSpec, columns_fingerprint
from cds_uploader.state import DatasetState, ResourceState
from cds_uploader.store import MemoryUploadStore
from cds_uploader.sync import upload_dataset
from tests.helpers.files import CPI_ROWS, write_xlsx
from tests.helpers.snapshots import assert_matches_snapshot
from tests.uploader.fake_dataspace import FakeDataSpace, SimulatedCrash
from tests.uploader.specs import DESCRIBED, DICTIONARY, FY23, FY24, file_spec

SNAPSHOTS = Path(__file__).parent / "snapshots"
NOW = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
FY23_TEXTS = DESCRIBED.column_texts("FY2022-23")
DESCRIBED_CALLS = 12  # add, update, metadata, (create, name, columns) x 2, dictionary x 3


def names(plan) -> list[str]:  # type: ignore[no-untyped-def]
    return [op.operation for op in plan.operations]


def uploaded(spec: DatasetSpec = DESCRIBED) -> DatasetState:
    """The dataset after a complete upload of FY23 and its dictionary."""
    return DatasetState(
        dataset_id="d-1",
        published=True,
        metadata_fingerprint=spec.fingerprint(),
        resources={
            ("FY2022-23", None): ResourceState(
                "r-23",
                FY23.sha256,
                "CPI All India, 2022-23",
                "XLSX",
                FY23.size,
                columns_fingerprint(FY23_TEXTS),
            )
        },
        dictionaries={
            DICTIONARY.file_name: ResourceState(
                "r-dict",
                DICTIONARY.sha256,
                "Data dictionary",
                "CSV",
                DICTIONARY.size,
                columns_fingerprint(DICTIONARY.columns),
            )
        },
    )


def test_columns_are_described_for_the_periods_that_have_them() -> None:
    assert list(FY23_TEXTS) == ["Group", "Rural", "Urban"]
    assert list(DESCRIBED.column_texts("FY2023-24")) == ["Group", "Rural", "Urban", "Combined"]


def test_a_new_dataset_describes_each_tables_columns_and_adds_its_dictionary() -> None:
    plan = plan_dataset(DESCRIBED, [FY24, FY23], DatasetState.new())

    assert names(plan) == [
        "addDataset", "updateDataset", "addUpdateDatasetMetadata",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
    ]  # fmt: skip
    assert plan.dictionaries == [(DICTIONARY, "new")]
    assert_matches_snapshot(
        describe_operations(plan.operations), SNAPSHOTS / "described_dataset.json"
    )


def test_a_file_dataspace_builds_no_table_for_gets_no_column_calls() -> None:
    pdf = file_spec("FY2022-23", "2022-23", "c", fmt="PDF")

    plan = plan_dataset(replace(DESCRIBED, dictionaries=[]), [pdf], DatasetState.new())

    assert "updateFileResourceSchema" not in names(plan)


def test_nothing_is_sent_when_columns_and_dictionary_are_up_to_date() -> None:
    assert plan_dataset(DESCRIBED, [FY23], uploaded()).operations == []


def test_new_column_text_is_sent_without_taking_a_published_dataset_down() -> None:
    edited = replace(DESCRIBED, columns=[replace(DESCRIBED.columns[0], text="The CPI item group.")])

    plan = plan_dataset(edited, [FY23], uploaded(edited))

    assert names(plan) == ["updateFileResourceSchema"]
    assert plan.operations[0].variables == {
        "resource": "r-23",
        "columns": {"Group": "The CPI item group."},
    }
    assert plan.needs_draft is False


def test_a_replaced_file_has_its_columns_described_again() -> None:
    changed = replace(FY23, sha256="f" * 64)

    plan = plan_dataset(DESCRIBED, [changed], uploaded())

    assert names(plan) == ["updateFileResource", "updateFileResourceSchema"]


def test_a_changed_dictionary_is_replaced_and_an_unwanted_one_deleted() -> None:
    renamed = replace(DICTIONARY, file_name="cpi-all-india_dictionary-from-2023-24.csv")
    edited = replace(DICTIONARY, content=DICTIONARY.content + "Rural,Index.,decimal,,,false,\n")

    replaced = plan_dataset(replace(DESCRIBED, dictionaries=[edited]), [FY23], uploaded())
    swapped = plan_dataset(replace(DESCRIBED, dictionaries=[renamed]), [FY23], uploaded())

    assert names(replaced) == ["updateFileResource", "updateFileResourceSchema"]
    assert replaced.dictionaries == [(edited, "new version")]
    assert names(swapped) == [
        "createFileResources", "updateFileResource", "updateFileResourceSchema",
        "deleteFileResource",
    ]  # fmt: skip
    assert swapped.removed_dictionaries == [DICTIONARY.file_name]


# Against an in-memory DataSpace ---------------------------------------------------------


def real_files(tmp_path: Path) -> list[FileSpec]:
    files = []
    for spec in (FY24, FY23):
        path = write_xlsx(tmp_path / spec.file_name, CPI_ROWS)
        files.append(replace(spec, path=path, size=path.stat().st_size))
    return files


def upload(
    dataspace: FakeDataSpace,
    store: MemoryUploadStore,
    files: list[FileSpec],
    spec: DatasetSpec = DESCRIBED,
) -> None:
    pacer = UploadPacer(MemoryCallLog(), posts_per_hour=900, sleep=lambda _: None)
    upload_dataset(spec, files, store, dataspace, pacer, lambda: NOW)  # type: ignore[arg-type]


def assert_described_once(dataspace: FakeDataSpace) -> None:
    by_name = {r.name: r for r in dataspace.resources.values()}
    assert sorted(by_name) == [
        "CPI All India, 2022-23",
        "CPI All India, 2023-24",
        "Data dictionary",
    ]
    assert by_name["CPI All India, 2022-23"].described() == FY23_TEXTS | {
        "Combined": "Description of column Combined"
    }
    assert by_name["CPI All India, 2023-24"].described() == DESCRIBED.column_texts("FY2023-24")
    dictionary = by_name["Data dictionary"]
    assert dictionary.versions == [DICTIONARY.data]
    assert dictionary.file_name == DICTIONARY.file_name
    assert dictionary.described() == DICTIONARY.columns | {
        name: f"Description of column {name}"
        for name in ("data_type", "unit", "allowed_values", "is_key", "notes")
    }


def test_dataspace_shows_the_descriptions_and_the_dictionary(tmp_path: Path) -> None:
    dataspace, store = FakeDataSpace(now=lambda: NOW), MemoryUploadStore()

    upload(dataspace, store, real_files(tmp_path))

    assert len(dataspace.mutations()) == DESCRIBED_CALLS
    assert_described_once(dataspace)


def test_uploading_again_sends_nothing(tmp_path: Path) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    upload(dataspace, store, files)
    sent = len(dataspace.calls)

    upload(dataspace, store, files)

    assert len(dataspace.calls) == sent


@pytest.mark.parametrize("how", ["before", "after", "unsure"])
@pytest.mark.parametrize("step", range(4, DESCRIBED_CALLS + 4))
def test_a_crash_at_any_step_resumes_without_a_duplicate(
    tmp_path: Path, step: int, how: str
) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    dataspace.fail(step, how)

    with pytest.raises((SimulatedCrash, UnsureWriteError)):
        upload(dataspace, store, files)
    dataspace.fail_at = None
    upload(dataspace, store, files)

    assert_described_once(dataspace)


def test_a_column_format_dataspace_rejects_is_sent_as_text(tmp_path: Path) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    original_index = dataspace._index

    def boolean_columns(resource, file):  # type: ignore[no-untyped-def]
        original_index(resource, file)
        for row in resource.schema:
            row["format"] = "BOOLEAN"

    dataspace._index = boolean_columns  # type: ignore[method-assign]

    upload(dataspace, store, files)

    [resource] = [r for r in dataspace.resources.values() if r.name == "CPI All India, 2023-24"]
    assert resource.described() == DESCRIBED.column_texts("FY2023-24")


def test_a_dictionary_an_interrupted_run_already_deleted_is_forgotten(tmp_path: Path) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    upload(dataspace, store, files)
    [old] = [r for r in dataspace.resources.values() if r.name == "Data dictionary"]
    del dataspace.resources[old.id]  # deleted on DataSpace, but the ledger never heard
    renamed = replace(DICTIONARY, file_name="cpi-all-india_dictionary-from-2023-24.csv")

    upload(dataspace, store, files, replace(DESCRIBED, dictionaries=[renamed]))

    assert list(store.dataset_state(DESCRIBED.key).dictionaries) == [renamed.file_name]
    assert [r.file_name for r in dataspace.dictionaries()] == [renamed.file_name]
