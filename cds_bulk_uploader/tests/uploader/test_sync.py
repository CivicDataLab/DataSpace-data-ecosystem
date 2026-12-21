"""
A crash after any step resumes without a duplicate: the uploader is stopped at every call in
turn — before DataSpace acts, after it acted but before the answer arrived, or with an
unclear timeout — and then run again.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cds_uploader.graphql import UnsureWriteError
from cds_uploader.pacing import MemoryCallLog, UploadPacer
from cds_uploader.recovery import RecoveryError
from cds_uploader.specs import FileSpec
from cds_uploader.store import MemoryUploadStore
from cds_uploader.sync import upload_dataset
from tests.helpers.files import CPI_ROWS, write_xlsx
from tests.uploader.fake_dataspace import FakeDataset, FakeDataSpace, SimulatedCrash
from tests.uploader.specs import FY23, FY24, SPEC

NOW = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
NEW_DATASET_CALLS = 7  # add, update, metadata, (create, name) x 2 — left as a draft


def real_files(tmp_path: Path) -> list[FileSpec]:
    files = []
    for spec in (FY24, FY23):
        path = write_xlsx(tmp_path / spec.file_name, CPI_ROWS)
        files.append(replace(spec, path=path, size=path.stat().st_size))
    return files


def upload(dataspace: FakeDataSpace, store: MemoryUploadStore, files: list[FileSpec]) -> None:
    pacer = UploadPacer(MemoryCallLog(), posts_per_hour=900, sleep=lambda _: None)
    upload_dataset(SPEC, files, store, dataspace, pacer, lambda: NOW)  # type: ignore[arg-type]


def assert_one_complete_dataset(dataspace: FakeDataSpace, store: MemoryUploadStore) -> None:
    [dataset] = dataspace.datasets.values()
    assert dataset.status == "DRAFT"
    assert dataset.title == SPEC.title
    assert [m["id"] for m in dataset.metadata] == ["1", "2", "3", "5", "4"]
    names = sorted(r.name for r in dataspace.resources.values())
    assert names == ["CPI All India, 2022-23", "CPI All India, 2023-24"]
    assert all(len(r.versions) == 1 for r in dataspace.resources.values())
    state = store.dataset_state(SPEC.key)
    assert state.dataset_id == dataset.id
    assert state.published is False
    assert {r.resource_id for r in state.resources.values()} == set(dataspace.resources)


def test_a_new_dataset_is_created_complete(tmp_path: Path) -> None:
    dataspace, store = FakeDataSpace(now=lambda: NOW), MemoryUploadStore()

    upload(dataspace, store, real_files(tmp_path))

    assert len(dataspace.mutations()) == NEW_DATASET_CALLS
    assert_one_complete_dataset(dataspace, store)


@pytest.mark.parametrize("how", ["before", "after", "unsure"])
@pytest.mark.parametrize("step", range(1, NEW_DATASET_CALLS + 1))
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

    assert_one_complete_dataset(dataspace, store)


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


def test_a_changed_file_becomes_a_new_version_of_the_same_resource(tmp_path: Path) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    upload(dataspace, store, files)
    (tmp_path / "changed").mkdir()
    changed = write_xlsx(
        tmp_path / "changed" / FY23.file_name, [*CPI_ROWS, ["Fuel", 1.0, 2.0, 3.0]]
    )
    files[1] = replace(files[1], path=changed, sha256="f" * 64, size=changed.stat().st_size)

    upload(dataspace, store, files)

    assert len(dataspace.resources) == 2
    assert sorted(len(r.versions) for r in dataspace.resources.values()) == [1, 2]


def retitle(dataspace: FakeDataSpace, store: MemoryUploadStore) -> None:
    retitled = replace(SPEC, title="Consumer Price Index (CPI), All India")
    pacer = UploadPacer(MemoryCallLog(), posts_per_hour=900, sleep=lambda _: None)
    upload_dataset(retitled, [], store, dataspace, pacer, lambda: NOW)  # type: ignore[arg-type]


def published_by_a_person(
    tmp_path: Path,
) -> tuple[FakeDataSpace, MemoryUploadStore, FakeDataset]:
    dataspace, store = FakeDataSpace(now=lambda: NOW), MemoryUploadStore()
    upload(dataspace, store, real_files(tmp_path))
    [dataset] = dataspace.datasets.values()
    dataset.status = "PUBLISHED"  # checked and published on DataSpace
    return dataspace, store, dataset


def test_a_metadata_change_to_a_draft_edits_it_and_leaves_it_for_a_person(tmp_path: Path) -> None:
    dataspace, store = FakeDataSpace(now=lambda: NOW), MemoryUploadStore()
    upload(dataspace, store, real_files(tmp_path))
    calls_before = len(dataspace.calls)

    retitle(dataspace, store)

    assert dataspace.calls[calls_before:] == [
        "DatasetStatus", "UpdateDataset", "AddUpdateDatasetMetadata",
    ]  # fmt: skip
    [dataset] = dataspace.datasets.values()
    assert (dataset.title, dataset.status) == ("Consumer Price Index (CPI), All India", "DRAFT")


def test_a_metadata_change_to_a_dataset_a_person_published_unpublishes_edits_and_republishes(
    tmp_path: Path,
) -> None:
    dataspace, store, dataset = published_by_a_person(tmp_path)
    calls_before = len(dataspace.calls)

    retitle(dataspace, store)

    assert dataspace.calls[calls_before:] == [
        "DatasetStatus", "UnPublishDataset", "UpdateDataset", "AddUpdateDatasetMetadata",
        "PublishDataset",
    ]  # fmt: skip
    assert (dataset.title, dataset.status) == ("Consumer Price Index (CPI), All India", "PUBLISHED")
    assert store.dataset_state(SPEC.key).published is True


@pytest.mark.parametrize("how", ["before", "after"])
@pytest.mark.parametrize("step", range(1, 6))  # status, unpublish, update, metadata, publish
def test_a_crash_while_editing_a_published_dataset_still_publishes_it_again(
    tmp_path: Path, step: int, how: str
) -> None:
    dataspace, store, dataset = published_by_a_person(tmp_path)
    dataspace.fail(len(dataspace.calls) + step, how)
    with pytest.raises(SimulatedCrash):
        retitle(dataspace, store)

    dataspace.fail_at = None
    retitle(dataspace, store)

    assert (dataset.title, dataset.status) == ("Consumer Price Index (CPI), All India", "PUBLISHED")
    state = store.dataset_state(SPEC.key)
    assert (state.published, state.republish) == (True, False)


def test_two_untitled_drafts_that_could_be_ours_stop_for_a_person(tmp_path: Path) -> None:
    dataspace, store, files = (
        FakeDataSpace(now=lambda: NOW),
        MemoryUploadStore(),
        real_files(tmp_path),
    )
    dataspace.fail(1, "after")
    with pytest.raises(SimulatedCrash):
        upload(dataspace, store, files)
    dataspace.fail_at = None
    dataspace._AddDataset(None, None, "civicdatalab", None)  # someone else's fresh draft

    with pytest.raises(RecoveryError, match="untitled drafts"):
        upload(dataspace, store, files)

    assert len(dataspace.datasets) == 2


def test_new_datasets_are_spaced_a_second_apart_and_posts_stay_under_the_hourly_limit() -> None:
    clock = [1000.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(round(seconds, 2))
        clock[0] += seconds

    pacer = UploadPacer(MemoryCallLog(), posts_per_hour=3, clock=lambda: clock[0], sleep=sleep)

    pacer.before_create()
    clock[0] += 0.5
    pacer.before_create()
    for _ in range(4):
        pacer.before_post()

    assert slept == [0.6, 3600.0]
