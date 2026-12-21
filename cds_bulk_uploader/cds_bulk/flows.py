"""
What `preview`, `upload` and `status` do once a workbook has been checked.

  preview  plans every dataset against this machine's store and writes the run folder:
           preview.md (what DataSpace will receive), dataspace-ops.json (the exact calls),
           and an estimate of how long the calls take at the hourly budget. Sends nothing.
  upload   one upload at a time on this machine (a file lock); the store is bound to
           DATASPACE_URL; datasets already on DataSpace are adopted by their Source
           identifier, and a new dataset whose title the organisation already has is held
           back; then, dataset by dataset, the files to send are staged under their upload
           names and the uploader resumes from the store and sends what is missing, paced
           under DataSpace's hourly limit. A dataset that fails is recorded and the others
           carry on; running it again resumes where it stopped. results.csv and the preview of
           what was sent are written to the run folder, and the run's log to upload.log
           (cds_bulk.run_log).
  status   what the store says DataSpace has, beside what the workbook lists.

cds-bulk uploads datasets for the first time. Once the data team publishes one, they maintain
it by hand on DataSpace, and cds-bulk never changes it again: before anything is sent for a
dataset the store knows, DataSpace is asked whether it is published (one read, only when there
is something to send), and a published one is skipped. cds_bulk.guard refuses publishing and
unpublishing outright, for a dataset published in the moment after that check.

The run folder is .runs/<project>/<date-time>/.
"""

import csv
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import structlog

from cds_bulk.adoption import adopt_existing_datasets
from cds_bulk.batch import Batch
from cds_bulk.guard import PublishingRefusedError, no_publishing
from cds_bulk.paths import RUNS_DIR
from cds_bulk.policy import Policy
from cds_bulk.staging import StagingError, staged
from cds_runner.ledger.dataspace import LedgerCallLog, LedgerUploadStore
from cds_runner.ledger.meta import bind_dataspace
from cds_runner.upload_lock import upload_lock
from cds_uploader.auth import SignInError
from cds_uploader.dryrun import write_operations
from cds_uploader.graphql import (
    DataSpaceClient,
    DataSpaceRefusedError,
    DataSpaceUnavailableError,
    UnsureWriteError,
)
from cds_uploader.mapper import DatasetPlan, plan_dataset, plan_datasets
from cds_uploader.pacing import UploadPacer
from cds_uploader.preview import render_preview
from cds_uploader.recovery import RecoveryError
from cds_uploader.specs import DatasetSpec, FileSpec
from cds_uploader.status import dataset_is_published
from cds_uploader.steps import MissingIdError
from cds_uploader.sync import upload_dataset

logger = structlog.get_logger(__name__)

MB = 1024 * 1024
# What stops one dataset; the others carry on and a later run resumes it.
DATASET_FAILURES = (
    DataSpaceRefusedError, DataSpaceUnavailableError, UnsureWriteError, RecoveryError,
    MissingIdError, StagingError, OSError,
)  # fmt: skip
# Each column description is preceded by a read of DataSpace's column ids for the resource.
READS_BEFORE = {"updateFileResourceSchema": 1}
LEFT_TO_THE_TEAM = "published on DataSpace, so the data team maintains it there; nothing was sent"


class AlreadyPublishedError(Exception):
    """DataSpace has published the dataset; cds-bulk leaves it to the data team."""


@dataclass(frozen=True)
class UploadLimits:
    posts_per_hour: int = 900
    max_upload_mb: int = 50

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * MB


@dataclass(frozen=True)
class RunFolder:
    path: Path

    @classmethod
    def new(cls, project: str, now: datetime, runs_dir: Path = RUNS_DIR) -> "RunFolder":
        path = runs_dir / project / now.strftime("%Y%m%d-%H%M%S")
        path.mkdir(parents=True, exist_ok=True)
        return cls(path)

    @property
    def preview(self) -> Path:
        return self.path / "preview.md"

    @property
    def operations(self) -> Path:
        return self.path / "dataspace-ops.json"

    @property
    def results(self) -> Path:
        return self.path / "results.csv"

    @property
    def log(self) -> Path:
        return self.path / "upload.log"

    @property
    def staging(self) -> Path:
        return self.path / "files"


@dataclass
class PreviewOutcome:
    plans: list[tuple[DatasetSpec, DatasetPlan]]
    calls: int
    published: list[str] = field(default_factory=list)  # keys left to the data team

    def hours(self, posts_per_hour: int) -> float:
        return self.calls / posts_per_hour


@dataclass
class DatasetResult:
    key: str
    title: str
    outcome: str  # sent, nothing to send, already published, failed, held back, not started
    dataset_id: str | None = None
    published: bool = False
    new: int = 0
    replaced: int = 0
    unchanged: int = 0
    held: int = 0
    reason: str = ""


@dataclass
class UploadOutcome:
    results: list[DatasetResult] = field(default_factory=list)
    plans: list[tuple[DatasetSpec, DatasetPlan]] = field(default_factory=list)
    # Why the whole upload stopped early: Keycloak refused the account, which no other dataset
    # would change (and a refused password is never sent twice).
    stopped: str | None = None

    @property
    def failures(self) -> list[DatasetResult]:
        return [r for r in self.results if r.outcome in ("failed", "held back", "not started")]


def count_calls(plans: list[tuple[DatasetSpec, DatasetPlan]]) -> int:
    """POSTs the plans take (DataSpace counts reads too)."""
    return sum(1 + READS_BEFORE.get(op.operation, 0) for _, plan in plans for op in plan.operations)


def preview_batch(
    batch: Batch,
    specs: list[DatasetSpec],
    files: list[FileSpec],
    store: LedgerUploadStore,
    policy: Policy,
    limits: UploadLimits,
    run: RunFolder,
) -> PreviewOutcome:
    """Plans every dataset against the store and writes the preview; sends nothing.

    A dataset the store last saw published is left out: the upload won't touch it. (The store
    can't know about one published since; the upload asks DataSpace before sending.)
    """
    published = [spec.key for spec in specs if store.dataset_state(spec.key).published]
    planned = [spec for spec in specs if spec.key not in published]
    plans = plan_datasets(planned, files, store.dataset_state, max_upload_bytes=limit_bytes(limits))
    write_operations(run.operations, [op for _, plan in plans for op in plan.operations])
    note = (
        "Preview: nothing was sent to DataSpace. New datasets will be left as drafts. Before "
        f"creating any, the upload checks {policy.organization}'s organisation on DataSpace for "
        "datasets with the same title, and holds those back."
    )
    text = render_preview(
        batch.project, policy.organization, plans, note=note, upload_limit_mb=limits.max_upload_mb
    )
    if published:
        text += (
            "\n#### Already published: left to the data team\n\n"
            + "\n".join(f"- `{key}`" for key in published)
            + "\n"
        )
    run.preview.write_text(text, encoding="utf-8")
    return PreviewOutcome(plans, count_calls(plans), published)


def upload_batch(
    batch: Batch,
    specs: list[DatasetSpec],
    files: list[FileSpec],
    ledger: sqlite3.Connection,
    dataspace_url: str,
    open_client: Callable[[Callable[[], None]], DataSpaceClient],
    policy: Policy,
    limits: UploadLimits,
    run: RunFolder,
    lock_path: Path,
    now: Callable[[], datetime],
    sleep: Callable[[float], None] | None = None,
) -> UploadOutcome:
    """Sends every dataset's missing calls, resuming from the store; see the module doc."""
    store = LedgerUploadStore(ledger, batch.project, {})
    outcome = UploadOutcome()
    with upload_lock(lock_path):
        bind_dataspace(ledger, dataspace_url)
        call_log = LedgerCallLog(ledger)
        pacer = (
            UploadPacer(call_log, limits.posts_per_hour, sleep=sleep)
            if sleep
            else UploadPacer(call_log, limits.posts_per_hour)
        )
        client = no_publishing(open_client(pacer.before_post))
        held_back: dict[str, str] = {}
        try:
            held_back = adopt_existing_datasets(
                specs, files, store, client, policy.source_identifier_label,
                policy.source_identifier_prefix, now(),
            )  # fmt: skip
        except SignInError as exc:
            outcome.stopped = str(exc)
        for spec in specs:
            result = DatasetResult(spec.key, spec.title, "failed")
            outcome.results.append(result)
            if outcome.stopped:
                result.outcome, result.reason = "not started", "the upload stopped"
                _note_state(result, store, spec.key)
                continue
            if spec.key in held_back:
                result.outcome, result.reason = "held back", held_back[spec.key]
                continue
            dataset_files = [f for f in files if f.dataset_key == spec.key]
            try:
                plan = _upload_one(spec, dataset_files, store, client, pacer, limits, run, now)
            except SignInError as exc:
                result.reason = outcome.stopped = str(exc)
                _note_state(result, store, spec.key)
                continue
            except (AlreadyPublishedError, PublishingRefusedError) as exc:
                result.outcome, result.reason = "already published", str(exc)
                logger.info("left a published dataset as it is", dataset=spec.key)
                _note_state(result, store, spec.key)
                continue
            except DATASET_FAILURES as exc:
                result.reason = str(exc) or type(exc).__name__
                logger.warning("dataset not finished", dataset=spec.key, reason=result.reason)
                _note_state(result, store, spec.key)
                continue
            outcome.plans.append((spec, plan))
            result.outcome = "sent" if plan.operations else "nothing to send"
            result.new, result.replaced = len(plan.new), len(plan.replaced)
            result.unchanged, result.held = len(plan.unchanged), len(plan.held)
            _note_state(result, store, spec.key)
    write_operations(run.operations, [op for _, plan in outcome.plans for op in plan.operations])
    run.preview.write_text(
        render_preview(
            batch.project, policy.organization, outcome.plans,
            note="What this upload sent to DataSpace.", upload_limit_mb=limits.max_upload_mb,
        ),
        encoding="utf-8",
    )  # fmt: skip
    write_results(run.results, outcome.results)
    return outcome


def _upload_one(
    spec: DatasetSpec,
    files: list[FileSpec],
    store: LedgerUploadStore,
    client: DataSpaceClient,
    pacer: UploadPacer,
    limits: UploadLimits,
    run: RunFolder,
    now: Callable[[], datetime],
) -> DatasetPlan:
    """Stages the files that will be sent, then lets the uploader resume and send.

    Raises AlreadyPublishedError, before anything is sent, for a dataset DataSpace has
    published: the data team maintains it by hand from then on.
    """
    state = store.dataset_state(spec.key)
    if state.published:
        raise AlreadyPublishedError(LEFT_TO_THE_TEAM)
    before = plan_dataset(spec, files, state, max_upload_bytes=limit_bytes(limits))
    asked = bool(before.operations) and state.dataset_id is not None
    if asked and dataset_is_published(client, spec, str(state.dataset_id)):  # one read
        store.set_published(spec.key, True, now())
        raise AlreadyPublishedError(LEFT_TO_THE_TEAM)
    # Recovery and the published-status check only ever send fewer files than this plan.
    to_send = {file.slot for file in [*before.new, *before.replaced]}
    sending = [file for file in files if file.slot in to_send]
    others = [file for file in files if file.slot not in to_send]
    with staged(sending, run.staging) as ready:
        return upload_dataset(
            spec, [*ready, *others], store, client, pacer, now,
            max_upload_bytes=limit_bytes(limits),
        )  # fmt: skip


def limit_bytes(limits: UploadLimits) -> int:
    return limits.max_upload_bytes


def _note_state(result: DatasetResult, store: LedgerUploadStore, key: str) -> None:
    state = store.dataset_state(key)
    result.dataset_id, result.published = state.dataset_id, state.published


RESULT_COLUMNS = (
    "dataset_key", "title", "outcome", "dataspace_id", "status", "new_files", "new_versions",
    "unchanged_files", "held_files", "reason",
)  # fmt: skip


def write_results(path: Path, results: list[DatasetResult]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(RESULT_COLUMNS)
        for r in results:
            status = ("published" if r.published else "draft") if r.dataset_id else ""
            writer.writerow(
                [
                    r.key, r.title, r.outcome, r.dataset_id or "", status, r.new, r.replaced,
                    r.unchanged, r.held, r.reason,
                ]
            )  # fmt: skip


@dataclass(frozen=True)
class DatasetStatus:
    key: str
    dataset_id: str | None
    published: bool
    listed: int  # files the workbook lists
    on_dataspace: int  # of those, slots the store has a resource for
    not_sent: list[str]  # slots with no resource yet ("2023", "2023 / kerala")


def batch_status(batch: Batch, store: LedgerUploadStore) -> list[DatasetStatus]:
    out = []
    for dataset in batch.datasets:
        state = store.dataset_state(dataset.key)
        files = batch.files_of(dataset.key)
        missing = [
            f.period if f.part is None else f"{f.period} / {f.part}"
            for f in files
            if f.slot not in state.resources
        ]
        out.append(
            DatasetStatus(
                dataset.key, state.dataset_id, state.published, len(files),
                len(files) - len(missing), missing,
            )
        )  # fmt: skip
    return out
