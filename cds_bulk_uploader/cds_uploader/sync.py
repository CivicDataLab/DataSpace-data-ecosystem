"""
upload_dataset — brings one dataset on DataSpace in line with its spec and files, one call
at a time, writing each call's result before the next, so a crash at any point resumes
from the last finished step and never creates anything twice.

  1. Finish what an earlier crash interrupted (adopt a dataset or resource DataSpace made
     but the ledger never heard about).
  2. Plan the calls against what the ledger says DataSpace has.
  3. If the edits need a draft, ask DataSpace whether a person has published the dataset
     since, and plan again: a published dataset is unpublished, edited and published again;
     a draft is edited and stays a draft. New datasets are always left as drafts.
  4. Note the files DataSpace already has and those held for a person.
  5. Send each call in order, recording its result.

A refusal, an outage or an unclear create stops this dataset with an error; the caller
records it and carries on with the scraper's other datasets. Running it again after a
complete upload sends nothing.

Docs: ./architecture.md
"""

from collections.abc import Callable
from datetime import datetime
from functools import partial

from cds_uploader.graphql import DataSpaceClient
from cds_uploader.mapper import DEFAULT_MAX_UPLOAD_BYTES, DatasetPlan, plan_dataset
from cds_uploader.pacing import UploadPacer
from cds_uploader.recovery import recover_unfinished_creates
from cds_uploader.specs import DatasetSpec, FileSpec
from cds_uploader.status import dataset_is_published
from cds_uploader.steps import send_operation
from cds_uploader.store import UploadStore


def upload_dataset(
    spec: DatasetSpec,
    files: list[FileSpec],
    store: UploadStore,
    client: DataSpaceClient,
    pacer: UploadPacer,
    now: Callable[[], datetime],
    *,
    unpublish_for_resource_changes: bool = False,
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> DatasetPlan:
    """Sends what this dataset needs and returns the plan that was carried out."""
    # Finish what an earlier crash interrupted, so nothing is created twice.
    recover_unfinished_creates(spec, store, client, now())

    # Plan the calls against what the ledger says DataSpace already has.
    plan_for = partial(
        plan_dataset,
        spec,
        files,
        unpublish_for_resource_changes=unpublish_for_resource_changes,
        max_upload_bytes=max_upload_bytes,
    )
    state = store.dataset_state(spec.key)
    plan = plan_for(state)

    # Edits that need a draft: ask DataSpace whether a person has published the dataset
    # since, and plan again with the answer.
    if plan.needs_draft and state.dataset_id is not None:
        store.set_published(spec.key, dataset_is_published(client, spec, state.dataset_id), now())
        plan = plan_for(store.dataset_state(spec.key))

    # Note the files DataSpace already has, and those waiting for a person.
    for file in plan.unchanged:
        store.mark_file(spec.key, file.slot, "unchanged", now())
    for file in plan.held:
        store.mark_file(spec.key, file.slot, "held", now())

    # Send each call in order, recording its result before the next.
    for operation in plan.operations:
        send_operation(operation, spec, store, client, pacer, now)
    return plan
