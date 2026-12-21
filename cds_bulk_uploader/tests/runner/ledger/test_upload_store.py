"""
The ledger keeps every upload step, so a new process after a crash resumes without a
duplicate — tested against the real SQLite ledger, reopened between attempts the way a
restarted job process would.
"""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cds_runner.ledger.connection import MIGRATIONS, open_ledger
from cds_runner.ledger.dataspace import LedgerCallLog, LedgerUploadStore, known_files_for
from cds_uploader.graphql import UnsureWriteError
from cds_uploader.pacing import UploadPacer
from cds_uploader.specs import DatasetSpec, FileSpec
from cds_uploader.state import ResourceState
from cds_uploader.store import ExistingResource
from cds_uploader.sync import upload_dataset
from tests.helpers.files import CPI_ROWS, write_xlsx
from tests.uploader.fake_dataspace import FakeDataSpace, SimulatedCrash
from tests.uploader.specs import FY23, FY24, SPEC

NOW = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)


def files(tmp_path: Path) -> list[FileSpec]:
    made = []
    for spec in (FY24, FY23):
        path = write_xlsx(tmp_path / spec.file_name, CPI_ROWS)
        made.append(replace(spec, path=path, size=path.stat().st_size))
    return made


def upload(
    ledger_path: Path, dataspace: FakeDataSpace, made: list[FileSpec], spec: DatasetSpec = SPEC
) -> None:
    ledger = open_ledger(ledger_path)
    try:
        store = LedgerUploadStore(ledger, "cpi-monthly", {})
        pacer = UploadPacer(LedgerCallLog(ledger), posts_per_hour=900, sleep=lambda _: None)
        upload_dataset(spec, made, store, dataspace, pacer, lambda: NOW)  # type: ignore[arg-type]
    finally:
        ledger.close()


@pytest.mark.parametrize("how", ["after", "unsure"])
@pytest.mark.parametrize("step", range(1, 8))
def test_a_restarted_process_resumes_from_the_ledger(tmp_path: Path, step: int, how: str) -> None:
    dataspace, made = FakeDataSpace(now=lambda: NOW), files(tmp_path)
    dataspace.fail(step, how)
    with pytest.raises((SimulatedCrash, UnsureWriteError)):
        upload(tmp_path / "ledger.db", dataspace, made)

    dataspace.fail_at = None
    upload(tmp_path / "ledger.db", dataspace, made)

    assert len(dataspace.datasets) == 1
    assert len(dataspace.resources) == 2
    [dataset] = dataspace.datasets.values()
    assert dataset.status == "DRAFT"
    ledger = open_ledger(tmp_path / "ledger.db")
    state = LedgerUploadStore(ledger, "cpi-monthly", {}).dataset_state(SPEC.key)
    assert state.dataset_id == dataset.id
    assert {r.resource_id for r in state.resources.values()} == set(dataspace.resources)
    sent = len(dataspace.calls)
    upload(tmp_path / "ledger.db", dataspace, made)
    assert len(dataspace.calls) == sent


@pytest.mark.parametrize("step", range(1, 6))  # status, unpublish, update, metadata, publish
def test_a_restarted_process_publishes_again_a_dataset_it_took_down_to_edit(
    tmp_path: Path, step: int
) -> None:
    dataspace, made = FakeDataSpace(now=lambda: NOW), files(tmp_path)
    upload(tmp_path / "ledger.db", dataspace, made)
    [dataset] = dataspace.datasets.values()
    dataset.status = "PUBLISHED"  # checked and published on DataSpace
    retitled = replace(SPEC, title="Consumer Price Index (CPI), All India")
    dataspace.fail(len(dataspace.calls) + step, "after")
    with pytest.raises(SimulatedCrash):
        upload(tmp_path / "ledger.db", dataspace, [], retitled)

    dataspace.fail_at = None
    upload(tmp_path / "ledger.db", dataspace, [], retitled)

    assert (dataset.title, dataset.status) == ("Consumer Price Index (CPI), All India", "PUBLISHED")
    state = LedgerUploadStore(open_ledger(tmp_path / "ledger.db"), "cpi-monthly", {}).dataset_state(
        SPEC.key
    )
    assert (state.published, state.republish) == (True, False)


def test_a_ledger_from_before_drafts_keeps_its_datasets_and_has_nothing_to_republish(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ledger.db"
    before = sqlite3.connect(path)
    for script in MIGRATIONS[:3]:
        before.executescript(script)
    before.execute("PRAGMA user_version = 3")
    before.execute(
        "INSERT INTO dataspace_datasets (scraper_id, dataset_key, organization, dataset_id, "
        "published, updated_at) VALUES ('cpi-monthly', ?, 'civicdatalab', 'd-1', 1, 'x')",
        (SPEC.key,),
    )
    before.commit()
    before.close()

    state = LedgerUploadStore(open_ledger(path), "cpi-monthly", {}).dataset_state(SPEC.key)

    assert (state.dataset_id, state.published, state.republish) == ("d-1", True, False)


def test_an_adopted_dataset_and_its_resources_arrive_together_with_unknown_fingerprints(
    tmp_path: Path,
) -> None:
    ledger = open_ledger(tmp_path / "ledger.db")
    store = LedgerUploadStore(ledger, "cpi-monthly", {})
    store.note_create_started(SPEC.key, "civicdatalab", NOW)
    store.clear_create_started(SPEC.key)  # a row with no id, as an emptied create leaves it
    resource = ResourceState("r-1", "", "CPI All India, 2023-24", "XLSX", 12_345)

    store.adopt_dataset(
        SPEC.key, "civicdatalab", "d-9", True,
        [ExistingResource(("FY2023-24", None), resource, "cpi-all-india_FY2023-24.xlsx")], NOW,
    )  # fmt: skip

    state = store.dataset_state(SPEC.key)
    assert (state.dataset_id, state.published) == ("d-9", True)
    assert state.resources == {("FY2023-24", None): resource}
    # Scrapers still see the adopted period, so they can skip it; its fingerprint is unknown.
    [known] = known_files_for(ledger, "cpi-monthly")["cpi-all-india"]
    assert (known.period, known.sha256) == ("FY2023-24", None)


def test_the_pacing_record_is_shared_through_the_ledger(tmp_path: Path) -> None:
    first = LedgerCallLog(open_ledger(tmp_path / "ledger.db"))
    first.add("post", 100.0)
    first.add("post", 200.0)

    second = LedgerCallLog(open_ledger(tmp_path / "ledger.db"))

    assert second.count_since("post", 150.0) == 1
    assert second.latest("post") == 200.0


@pytest.mark.parametrize("how", ["after", "unsure"])
@pytest.mark.parametrize("step", range(4, 16))
def test_column_descriptions_and_the_dictionary_resume_from_the_ledger(
    tmp_path: Path, step: int, how: str
) -> None:
    from tests.uploader.specs import DESCRIBED

    dataspace, made = FakeDataSpace(now=lambda: NOW), files(tmp_path)
    dataspace.fail(step, how)
    with pytest.raises((SimulatedCrash, UnsureWriteError)):
        upload(tmp_path / "ledger.db", dataspace, made, DESCRIBED)

    dataspace.fail_at = None
    upload(tmp_path / "ledger.db", dataspace, made, DESCRIBED)
    sent = len(dataspace.calls)
    upload(tmp_path / "ledger.db", dataspace, made, DESCRIBED)

    assert len(dataspace.calls) == sent  # everything was recorded: nothing to send again
    assert len(dataspace.dictionaries()) == 1
    assert all(len(r.versions) == 1 for r in dataspace.resources.values())
    store = LedgerUploadStore(open_ledger(tmp_path / "ledger.db"), "cpi-monthly", {})
    assert list(store.dataset_state(SPEC.key).dictionaries) == ["cpi-all-india_dictionary.csv"]
    assert known_files_for(store._db, "cpi-monthly")["cpi-all-india"][0].period == "FY2022-23"


def test_a_ledger_from_before_columns_reads_its_resources_as_never_described(
    tmp_path: Path,
) -> None:
    path = tmp_path / "ledger.db"
    before = sqlite3.connect(path)
    for script in MIGRATIONS[:4]:
        before.executescript(script)
    before.execute("PRAGMA user_version = 4")
    before.execute(
        "INSERT INTO dataspace_datasets (scraper_id, dataset_key, organization, dataset_id, "
        "published, updated_at) VALUES ('cpi-monthly', ?, 'civicdatalab', 'd-1', 1, 'x')",
        (SPEC.key,),
    )
    before.execute(
        "INSERT INTO dataspace_resources (scraper_id, dataset_key, period, part, file_name, "
        "resource_id, sha256, size, name, format, updated_at) VALUES ('cpi-monthly', ?, "
        "'FY2022-23', '', 'f.xlsx', 'r-1', 'abc', 10, 'CPI', 'XLSX', 'x')",
        (SPEC.key,),
    )
    before.commit()
    before.close()

    state = LedgerUploadStore(open_ledger(path), "cpi-monthly", {}).dataset_state(SPEC.key)

    assert state.resources[("FY2022-23", None)].columns_fp == ""
    assert state.dictionaries == {}
