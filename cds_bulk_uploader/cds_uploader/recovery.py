"""
recover_unfinished_creates — finishes what a crash interrupted, so nothing is created twice.

Creating is the only step that cannot simply be repeated: DataSpace may have created the
dataset or resource even though our process died before saving its id. The store's notes
say when that may have happened:

  - A dataset whose creation started but whose id was never saved. DataSpace names a new
    dataset "New dataset <time>" until updateDataset gives it a title, and uploads on this
    server run one at a time, so an unclaimed draft with that name in the organisation is
    ours: exactly one → adopt it; none → it was never created, create again; more than one
    → stop and ask a person (they are listed in the error).
  - A resource upload that started but whose id was never saved. DataSpace names a new
    resource after its file, and our file names are unique per dataset, period and part:
    exactly one unclaimed resource with that name → adopt it; none → upload again. A data
    dictionary's upload is matched the same way, by its file name.
"""

from datetime import UTC, datetime, timedelta

from cds_uploader.graphql import DataSpaceClient
from cds_uploader.queries import DATASET_RESOURCES, DRAFT_DATASETS, PAGE_SIZE
from cds_uploader.responses import dataset_resources, draft_datasets
from cds_uploader.specs import DatasetSpec
from cds_uploader.state import ResourceState
from cds_uploader.store import PendingUpload, UploadStore

NEW_DATASET_TITLE = "New dataset "
# DataSpace's `created` may be in its own time zone; a day either side is plenty to tell
# today's orphan from an old abandoned draft.
CREATED_WINDOW = timedelta(days=1)


class RecoveryError(Exception):
    """What a crash left behind cannot be matched safely; a person must look."""


def recover_unfinished_creates(
    spec: DatasetSpec, store: UploadStore, client: DataSpaceClient, now: datetime
) -> None:
    started = store.create_started_at(spec.key)
    if started is not None and store.dataset_state(spec.key).dataset_id is None:
        _recover_dataset(spec, store, client, started, now)
    dataset_id = store.dataset_state(spec.key).dataset_id
    for slot, pending in store.pending_uploads(spec.key).items():
        found = _unclaimed_resource(spec, store, client, dataset_id, pending)
        if found is not None:
            store.save_resource(spec.key, slot, found, now)
        else:
            store.clear_upload_started(spec.key, slot)
    for file_name, pending in store.pending_dictionaries(spec.key).items():
        found = _unclaimed_resource(spec, store, client, dataset_id, pending)
        if found is not None:
            store.save_dictionary(spec.key, file_name, found, now)
        else:
            store.clear_dictionary_started(spec.key, file_name)


def _unclaimed_resource(
    spec: DatasetSpec,
    store: UploadStore,
    client: DataSpaceClient,
    dataset_id: str | None,
    pending: PendingUpload,
) -> ResourceState | None:
    """The one resource DataSpace made from this upload, or None if it never made one."""
    if dataset_id is None:
        return None
    state = store.dataset_state(spec.key)
    claimed = {r.resource_id for r in [*state.resources.values(), *state.dictionaries.values()]}
    answer = client.call(
        DATASET_RESOURCES, {"datasetId": dataset_id}, organization=spec.organization
    )
    matches = [
        rid
        for rid, name in dataset_resources(answer)
        if name == pending.file_name and rid not in claimed
    ]
    if len(matches) > 1:
        raise RecoveryError(
            f"{spec.key}: {len(matches)} resources named {pending.file_name}: {matches}"
        )
    if not matches:
        return None
    return ResourceState(
        matches[0], pending.sha256, pending.file_name, pending.format, pending.size
    )


def _recover_dataset(
    spec: DatasetSpec, store: UploadStore, client: DataSpaceClient, started: datetime, now: datetime
) -> None:
    answer = client.call(
        DRAFT_DATASETS,
        {"pagination": {"offset": 0, "limit": PAGE_SIZE}},
        organization=spec.organization,
    )
    claimed = store.known_dataset_ids()
    orphans = [
        dataset_id
        for dataset_id, title, created in draft_datasets(answer)
        if title.startswith(NEW_DATASET_TITLE)
        and dataset_id not in claimed
        and (created is None or abs(_aware(created) - _aware(started)) <= CREATED_WINDOW)
    ]
    if len(orphans) > 1:
        raise RecoveryError(
            f"{spec.key}: {len(orphans)} untitled drafts in {spec.organization} could be ours "
            f"({', '.join(orphans)}); delete the extras on DataSpace and run again"
        )
    if orphans:
        store.save_dataset_id(spec.key, orphans[0], now)
    else:
        store.clear_create_started(spec.key)


def _aware(moment: datetime) -> datetime:
    """A time with a zone; one without is taken as UTC (the window is a day wide)."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
