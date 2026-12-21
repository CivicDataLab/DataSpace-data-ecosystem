"""
The upload, end to end, against the in-memory DataSpace the uploader's own tests use: drafts
the first time, nothing the second, adoption when the store is lost, resuming after a crash, a
published dataset left to the data team, and no second copy of a dataset already there.
"""

import csv
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cds_bulk.flows import (
    RunFolder,
    UploadLimits,
    UploadOutcome,
    batch_status,
    count_calls,
    preview_batch,
    upload_batch,
)
from cds_bulk.pipeline import CheckedWorkbook
from cds_runner.ledger.connection import open_ledger
from cds_runner.ledger.dataspace import LedgerUploadStore
from cds_runner.ledger.meta import LedgerBoundElsewhereError
from tests.bulk.helpers import NOW, POLICY, Batch, FakeDataSpace, check, two_datasets
from tests.uploader.fake_dataspace import SimulatedCrash

URL = "https://dataspace.test"


class Setup:
    def __init__(self, folder: Path, batch: Batch) -> None:
        self.folder = folder
        self.batch = batch
        self.workbook = batch.write(folder)
        self.store_path = folder / "store" / "ledger.db"
        self.runs = folder / "runs"
        self.dataspace = FakeDataSpace()
        self.ledger: sqlite3.Connection = open_ledger(self.store_path)

    def check(self) -> CheckedWorkbook:
        result = check(self.workbook)
        assert result.ok, [str(p) for p in result.problems]
        return result

    def upload(self, only: set[str] | None = None) -> UploadOutcome:
        result = self.check()
        assert result.batch is not None
        specs = [s for s in result.specs if only is None or s.key in only]
        files = [f for f in result.file_specs if only is None or f.dataset_key in only]
        return upload_batch(
            result.batch, specs, files, self.ledger, URL, lambda _: self.dataspace,  # type: ignore[arg-type,return-value]
            POLICY, UploadLimits(), RunFolder.new("test-project", NOW, self.runs),
            self.folder / "upload.lock", lambda: NOW, sleep=lambda _: None,
        )  # fmt: skip

    def rewrite(self) -> None:
        """The workbook saved again after a change to self.batch."""
        self.workbook = self.batch.write(self.folder)

    def reopen(self) -> None:
        """As if the process ended and a new one started."""
        self.ledger.close()
        self.ledger = open_ledger(self.store_path)


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    s = Setup(tmp_path, two_datasets())
    yield s
    s.ledger.close()
    assert s.dataspace.publishing_calls() == []  # cds-bulk never publishes or unpublishes


def test_the_first_upload_leaves_drafts(setup: Setup) -> None:
    outcome = setup.upload()
    assert [r.outcome for r in outcome.results] == ["sent", "sent"]
    fake = setup.dataspace
    assert len(fake.datasets) == 2
    assert {d.status for d in fake.datasets.values()} == {"DRAFT"}
    assert sorted(d.title for d in fake.datasets.values()) == [
        "Monthly rainfall by district",
        "Rainfall by district",
    ]
    assert sorted(r.file_name for r in fake.data_resources()) == [
        "rainfall-monthly_2024-01.csv",
        "rainfall_2022.csv",
        "rainfall_2023.csv",
    ]
    assert len(fake.dictionaries()) == 2
    assert "publishDataset" not in fake.calls and "PublishDataset" not in fake.calls
    resource = next(r for r in fake.data_resources() if r.file_name == "rainfall_2022.csv")
    assert resource.name == "Rainfall by district, 2022"
    assert resource.described()["rainfall_mm"] == "Rainfall in the year. Unit: mm."


def test_staged_copies_are_removed(setup: Setup) -> None:
    setup.upload()
    staged = list(setup.runs.rglob("files/*"))
    assert staged == []


def test_results_csv(setup: Setup) -> None:
    setup.upload()
    [results] = list(setup.runs.rglob("results.csv"))
    rows = list(csv.DictReader(results.open(encoding="utf-8")))
    assert [(r["dataset_key"], r["outcome"], r["status"], r["new_files"]) for r in rows] == [
        ("rainfall", "sent", "draft", "2"),
        ("rainfall-monthly", "sent", "draft", "1"),
    ]
    assert all(r["dataspace_id"].startswith("d-") for r in rows)


def test_a_second_upload_sends_nothing(setup: Setup) -> None:
    setup.upload()
    before = len(setup.dataspace.calls)
    outcome = setup.upload()
    assert [r.outcome for r in outcome.results] == ["nothing to send", "nothing to send"]
    assert len(setup.dataspace.calls) == before


def test_a_changed_file_is_sent_as_a_new_version(setup: Setup) -> None:
    setup.upload()
    path = setup.folder / "data" / "rainfall" / "2023.csv"
    path.write_text("district,rainfall_mm\nAlappuzha,2700.0\n")
    outcome = setup.upload()
    rainfall = outcome.results[0]
    assert (rainfall.outcome, rainfall.replaced, rainfall.unchanged) == ("sent", 1, 1)
    resource = next(r for r in setup.dataspace.data_resources() if r.file_name.endswith("2023.csv"))
    assert len(resource.versions) == 2
    assert setup.dataspace.mutations().count("AddDataset") == 2


def test_changed_metadata_updates_the_draft(setup: Setup) -> None:
    setup.upload()
    setup.batch.datasets[0]["title"] = "Rainfall in each district"
    setup.rewrite()
    calls = len(setup.dataspace.calls)
    setup.upload()
    new_calls = setup.dataspace.calls[calls:]
    assert "UpdateDataset" in new_calls
    assert "CreateFileResources" not in new_calls
    titles = sorted(d.title for d in setup.dataspace.datasets.values())
    assert titles == ["Monthly rainfall by district", "Rainfall in each district"]


def test_a_lost_store_adopts_instead_of_creating_again(setup: Setup) -> None:
    setup.upload()
    setup.ledger.close()
    setup.store_path.unlink()
    setup.ledger = open_ledger(setup.store_path)
    calls = len(setup.dataspace.calls)
    outcome = setup.upload()
    assert len(setup.dataspace.datasets) == 2
    new_calls = setup.dataspace.calls[calls:]
    assert "AddDataset" not in new_calls
    assert "CreateFileResources" not in new_calls
    assert "UpdateFileResource" not in new_calls  # no file is sent again
    # What was sent about each dataset isn't known after adoption, so it is sent once more.
    assert [(r.new, r.replaced, r.unchanged) for r in outcome.results] == [(0, 0, 2), (0, 0, 1)]
    assert set(new_calls) == {
        "OrganizationDatasets", "DatasetStatus", "UpdateDataset", "AddUpdateDatasetMetadata",
        "ResourceSchema", "UpdateFileResourceSchema",
    }  # fmt: skip
    calls = len(setup.dataspace.calls)
    again = setup.upload()
    assert [r.outcome for r in again.results] == ["nothing to send", "nothing to send"]
    assert len(setup.dataspace.calls) == calls


# A first upload of the two datasets is 27 calls: the organisation's list, then 15 and 11.
@pytest.mark.parametrize("call", range(1, 28))
def test_a_crash_anywhere_resumes_without_duplicates(setup: Setup, call: int) -> None:
    setup.dataspace.fail(call, "after")
    with pytest.raises(SimulatedCrash):
        setup.upload()
    setup.dataspace.fail_at = None
    setup.reopen()
    outcome = setup.upload()
    assert not outcome.failures
    assert len(setup.dataspace.datasets) == 2
    assert len(setup.dataspace.data_resources()) == 3
    assert len(setup.dataspace.dictionaries()) == 2
    again = setup.upload()
    assert [r.outcome for r in again.results] == ["nothing to send", "nothing to send"]


@pytest.mark.parametrize("call", [2, 5, 9, 17, 20])
def test_an_unsure_write_fails_one_dataset_and_the_next_run_finishes_it(
    setup: Setup, call: int
) -> None:
    setup.dataspace.fail(call, "unsure")
    first = setup.upload()
    assert sorted(r.outcome for r in first.results) == ["failed", "sent"]
    setup.dataspace.fail_at = None
    setup.upload()
    assert len(setup.dataspace.datasets) == 2
    assert len(setup.dataspace.data_resources()) == 3
    again = setup.upload()
    assert [r.outcome for r in again.results] == ["nothing to send", "nothing to send"]


def test_a_full_first_run_is_27_calls(setup: Setup) -> None:
    setup.upload()
    assert len(setup.dataspace.calls) == 27


def test_a_file_changed_after_the_check_fails_only_its_dataset(setup: Setup) -> None:
    result = setup.check()
    assert result.batch is not None
    (setup.folder / "data" / "rainfall" / "2022.csv").write_text("district,rainfall_mm\nX,1\n")
    outcome = upload_batch(
        result.batch, result.specs, result.file_specs, setup.ledger, URL,
        lambda _: setup.dataspace,  # type: ignore[arg-type,return-value]
        POLICY, UploadLimits(), RunFolder.new("test-project", NOW, setup.runs),
        setup.folder / "upload.lock", lambda: NOW, sleep=lambda _: None,
    )  # fmt: skip
    assert [r.outcome for r in outcome.results] == ["failed", "sent"]
    assert "changed after it was checked" in outcome.results[0].reason


def test_a_refused_call_fails_only_its_dataset(setup: Setup) -> None:
    from cds_uploader.graphql import DataSpaceRefusedError

    original = setup.dataspace.call
    count = {"n": 0}

    def refuse_first_create(document: str, variables: dict[str, object], **kw: object) -> object:
        if "CreateFileResources" in document and count["n"] == 0:
            count["n"] += 1
            raise DataSpaceRefusedError("createFileResources: file too large")
        return original(document, variables, **kw)  # type: ignore[arg-type]

    setup.dataspace.call = refuse_first_create  # type: ignore[method-assign,assignment]
    outcome = setup.upload()
    assert [r.outcome for r in outcome.results] == ["failed", "sent"]
    assert outcome.results[0].reason == "createFileResources: file too large"
    assert outcome.results[0].dataset_id is not None  # the draft exists; the next run resumes
    setup.dataspace.call = original  # type: ignore[method-assign]
    again = setup.upload()
    assert [r.outcome for r in again.results] == ["sent", "nothing to send"]
    assert len(setup.dataspace.datasets) == 2


def test_only_some_datasets(setup: Setup) -> None:
    outcome = setup.upload(only={"rainfall-monthly"})
    assert [r.key for r in outcome.results] == ["rainfall-monthly"]
    assert len(setup.dataspace.datasets) == 1


def test_the_store_belongs_to_one_dataspace(setup: Setup) -> None:
    setup.upload()
    result = setup.check()
    assert result.batch is not None
    with pytest.raises(LedgerBoundElsewhereError):
        upload_batch(
            result.batch, result.specs, result.file_specs, setup.ledger,
            "https://another.dataspace.test", lambda _: setup.dataspace,  # type: ignore[arg-type,return-value]
            POLICY, UploadLimits(), RunFolder.new("test-project", NOW, setup.runs),
            setup.folder / "upload.lock", lambda: NOW, sleep=lambda _: None,
        )  # fmt: skip


def test_preview_and_status_follow_the_store(setup: Setup) -> None:
    result = setup.check()
    assert result.batch is not None
    store = LedgerUploadStore(setup.ledger, "test-project", {})
    run = RunFolder.new("test-project", NOW, setup.runs)
    before = preview_batch(
        result.batch, result.specs, result.file_specs, store, POLICY, UploadLimits(), run
    )
    # 2 datasets x 3 calls, 5 resources (3 files, 2 dictionaries) x 3 calls + a column read each
    assert before.calls == count_calls(before.plans) == 2 * 3 + 5 * 4
    assert "Rainfall by district" in run.preview.read_text(encoding="utf-8")
    assert run.operations.is_file()
    assert [s.dataset_id for s in batch_status(result.batch, store)] == [None, None]

    setup.upload()
    after = preview_batch(
        result.batch, result.specs, result.file_specs, store, POLICY, UploadLimits(), run
    )
    assert after.calls == 0
    status = batch_status(result.batch, store)
    assert [(s.key, s.on_dataspace, s.listed, s.not_sent) for s in status] == [
        ("rainfall", 2, 2, []),
        ("rainfall-monthly", 1, 1, []),
    ]
    assert all(s.dataset_id and not s.published for s in status)


# Published datasets: the data team's from then on -----------------------------------------


def published_by_the_team(setup: Setup, title: str = "Rainfall by district") -> str:
    """Uploads the batch, then a person publishes one dataset on DataSpace."""
    setup.upload()
    dataset = setup.dataspace.titled(title)
    dataset.status = "PUBLISHED"
    return dataset.id


def test_a_published_dataset_is_left_alone_when_its_metadata_changes(setup: Setup) -> None:
    dataset_id = published_by_the_team(setup)
    setup.batch.datasets[0]["title"] = "Rainfall in each district"
    setup.rewrite()
    calls = len(setup.dataspace.calls)
    outcome = setup.upload()
    assert [(r.key, r.outcome) for r in outcome.results] == [
        ("rainfall", "already published"),
        ("rainfall-monthly", "nothing to send"),
    ]
    assert setup.dataspace.calls[calls:] == ["DatasetStatus"]  # one read, nothing sent
    assert setup.dataspace.datasets[dataset_id].title == "Rainfall by district"
    assert outcome.results[0].published and not outcome.failures
    # Now the store knows: the next run doesn't even ask.
    calls = len(setup.dataspace.calls)
    again = setup.upload()
    assert again.results[0].outcome == "already published"
    assert len(setup.dataspace.calls) == calls


def test_a_new_file_for_a_published_dataset_is_not_sent(setup: Setup) -> None:
    published_by_the_team(setup)
    setup.batch.files.append(
        {"dataset_key": "rainfall", "file": "rainfall/2024.csv", "period": "2024"}
    )
    setup.batch.tables["rainfall/2024.csv"] = [["district", "rainfall_mm"], ["Alappuzha", "1.0"]]
    setup.rewrite()
    resources = len(setup.dataspace.resources)
    outcome = setup.upload()
    assert outcome.results[0].outcome == "already published"
    assert len(setup.dataspace.resources) == resources
    assert "CreateFileResources" not in setup.dataspace.calls[-3:]


def test_a_changed_file_of_a_published_dataset_is_not_sent(setup: Setup) -> None:
    published_by_the_team(setup)
    (setup.folder / "data" / "rainfall" / "2023.csv").write_text("district,rainfall_mm\nA,1\n")
    outcome = setup.upload()
    assert outcome.results[0].outcome == "already published"
    assert all(len(r.versions) == 1 for r in setup.dataspace.data_resources())


def test_a_dataset_published_during_the_upload_is_not_unpublished(setup: Setup) -> None:
    setup.upload()
    fake = setup.dataspace
    answer_status = fake._DatasetStatus

    def answer_then_publish(_input: Any, variables: dict[str, Any], *rest: Any) -> Any:
        """DataSpace says draft, and a person publishes it a moment later."""
        answer = answer_status(_input, variables, *rest)
        fake.datasets[variables["datasetId"]].status = "PUBLISHED"
        return answer

    fake._DatasetStatus = answer_then_publish  # type: ignore[method-assign]
    setup.batch.datasets[0]["title"] = "Rainfall in each district"
    setup.rewrite()
    calls = len(fake.calls)
    outcome = setup.upload()
    assert outcome.results[0].outcome == "already published"
    assert "never unpublishes" in outcome.results[0].reason
    assert fake.calls[calls:] == ["DatasetStatus", "DatasetStatus"]  # ours, then the uploader's
    assert fake.titled("Rainfall by district").status == "PUBLISHED"
    calls = len(fake.calls)
    assert setup.upload().results[0].outcome == "already published"
    assert len(fake.calls) == calls


def test_the_preview_leaves_out_published_datasets(setup: Setup) -> None:
    published_by_the_team(setup)
    setup.batch.datasets[0]["title"] = "Rainfall in each district"
    setup.rewrite()
    setup.upload()  # the store learns it is published
    result = setup.check()
    assert result.batch is not None
    store = LedgerUploadStore(setup.ledger, "test-project", {})
    run = RunFolder.new("test-project", NOW, setup.runs)
    preview = preview_batch(
        result.batch, result.specs, result.file_specs, store, POLICY, UploadLimits(), run
    )
    assert preview.published == ["rainfall"]
    assert [spec.key for spec, _ in preview.plans] == ["rainfall-monthly"]
    assert preview.calls == 0
    assert "Already published: left to the data team" in run.preview.read_text(encoding="utf-8")


# No second copy of a dataset already on DataSpace ------------------------------------------


@pytest.mark.parametrize("status", ["PUBLISHED", "DRAFT"])
def test_a_dataset_whose_title_dataspace_has_is_held_back(setup: Setup, status: str) -> None:
    by_hand = setup.dataspace.made_by_hand("Rainfall  by District", status=status)
    outcome = setup.upload()
    assert [(r.key, r.outcome) for r in outcome.results] == [
        ("rainfall", "held back"),
        ("rainfall-monthly", "sent"),
    ]
    reason = outcome.results[0].reason
    assert "DataSpace already has a dataset titled 'Rainfall  by District'" in reason
    assert f"{by_hand} ({status.lower()})" in reason
    assert setup.dataspace.mutations().count("AddDataset") == 1
    # A different title: a different dataset, created.
    setup.batch.datasets[0]["title"] = "Rainfall by district, Kerala"
    setup.rewrite()
    assert setup.upload().results[0].outcome == "sent"


def test_our_own_datasets_never_clash_with_themselves(setup: Setup) -> None:
    setup.upload()
    setup.ledger.close()
    setup.store_path.unlink()
    setup.ledger = open_ledger(setup.store_path)
    outcome = setup.upload()  # adopted by Source identifier, though the titles match
    assert not outcome.failures
    assert len(setup.dataspace.datasets) == 2


def test_two_datasets_with_one_title_in_a_workbook_is_an_error(tmp_path: Path) -> None:
    batch = two_datasets()
    batch.datasets[1]["title"] = "rainfall BY district"
    found = [str(p) for p in check(batch.write(tmp_path)).problems if p.level == "error"]
    assert "datasets!B3: the same title as datasets!B2; each dataset needs its own title" in found
