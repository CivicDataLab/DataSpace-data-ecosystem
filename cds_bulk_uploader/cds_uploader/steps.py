"""
send_operation — sends one planned call and writes its result to the store before
returning, so the next call (or the next attempt after a crash) starts from the truth.

  addDataset             note "create started", create, save the new id
  updateDataset          send; DataSpace answers the dataset or its refusal
  addUpdateDatasetMetadata  send; save the fingerprint of what was applied
  createFileResources    note "upload started" with the file's fingerprint, upload, save the id
                         (a data dictionary the same way, its CSV written to a temporary file)
  updateFileResource     send; save the new name (and fingerprint, when a file went up);
                         the file counts as uploaded once its resource is named or replaced
  updateFileResourceSchema  read the resource's column table (its row ids change whenever
                         DataSpace rebuilds it), send the descriptions for the columns it has,
                         each with the format DataSpace already gave it (so it does not rebuild
                         the table), save the fingerprint of what was sent
  deleteFileResource     send; forget the data dictionary (also when DataSpace refuses because
                         an interrupted attempt already deleted it: its dataset no longer
                         lists it)
  unPublishDataset       note "publish again" first (a crash from here on still republishes
                         it), send, save that it is a draft
  publishDataset         send; save that it is published (which clears the note)

Placeholder ids (Ref) are filled in from the store just before sending.
"""

import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from cds_uploader.graphql import DataSpaceClient, DataSpaceRefusedError
from cds_uploader.operations import Operation, Ref
from cds_uploader.pacing import UploadPacer
from cds_uploader.queries import DATASET_RESOURCES, RESOURCE_SCHEMA
from cds_uploader.responses import (
    check_deleted,
    check_mutation_response,
    check_object,
    created_resource_id,
    dataset_resources,
    new_dataset_id,
    resource_schema,
)
from cds_uploader.specs import DatasetSpec, columns_fingerprint
from cds_uploader.state import ResourceState
from cds_uploader.store import PendingUpload, Slot, UploadStore

# The formats DataSpace accepts when a column is described; it lists BOOLEAN columns but takes
# no BOOLEAN back, so those are sent as STRING (it then rebuilds the table, keeping descriptions).
SCHEMA_INPUT_FORMATS = {"STRING", "NUMBER", "INTEGER", "DATE"}


class MissingIdError(Exception):
    """A call needs an id an earlier step should have saved."""


def send_operation(
    op: Operation,
    spec: DatasetSpec,
    store: UploadStore,
    client: DataSpaceClient,
    pacer: UploadPacer,
    now: Callable[[], datetime],
) -> None:
    variables = fill_in_ids(op.variables, store)
    organization = spec.organization
    match op.operation:
        case "addDataset":
            pacer.before_create()
            store.note_create_started(spec.key, organization, now())
            data = client.call(op.document, variables, organization=organization, repeatable=False)
            store.save_dataset_id(spec.key, new_dataset_id(data), now())
        case "addUpdateDatasetMetadata":
            data = client.call(op.document, variables, organization=organization)
            check_mutation_response(data, op.operation)
            store.save_metadata_applied(spec.key, spec.fingerprint(), now())
        case "createFileResources" if op.dictionary is not None:
            dictionary = op.dictionary
            pending = PendingUpload(dictionary.file_name, dictionary.sha256, dictionary.size, "CSV")
            store.note_dictionary_started(spec.key, pending, now())
            with _upload_file(op) as path:
                data = client.call(
                    op.document, variables, organization=organization, repeatable=False,
                    file=path, file_variable=op.file_variable,
                )  # fmt: skip
            resource = ResourceState(
                created_resource_id(data), dictionary.sha256, dictionary.file_name, "CSV",
                dictionary.size,
            )  # fmt: skip
            store.save_dictionary(spec.key, dictionary.file_name, resource, now())
        case "createFileResources":
            file = op.upload
            assert file is not None
            pending = PendingUpload(file.file_name, file.sha256, file.size, file.format)
            store.note_upload_started(spec.key, file.slot, pending, now())
            data = client.call(
                op.document, variables, organization=organization, repeatable=False,
                file=file.path, file_variable=op.file_variable,
            )  # fmt: skip
            resource = ResourceState(
                created_resource_id(data), file.sha256, file.file_name, file.format, file.size
            )
            store.save_resource(spec.key, file.slot, resource, now())
        case "updateFileResource":
            with _upload_file(op) as path:
                data = client.call(
                    op.document,
                    variables,
                    organization=organization,
                    repeatable=op.repeatable,
                    file=path,
                    file_variable=op.file_variable,
                )
            check_object(data, op.operation)
            _save_resource_update(op, variables, spec, store, now())
        case "updateFileResourceSchema":
            _describe_columns(op, variables, spec, store, client, now())
        case "deleteFileResource":
            _delete_dictionary(op, variables, spec, store, client)
        case "unPublishDataset":
            store.note_republish(spec.key, now())
            data = client.call(op.document, variables, organization=organization)
            check_object(data, op.operation)
            store.set_published(spec.key, False, now())
        case "publishDataset":
            data = client.call(op.document, variables, organization=organization)
            check_object(data, op.operation)
            store.set_published(spec.key, True, now())
        case "updateDataset":
            data = client.call(op.document, variables, organization=organization)
            check_object(data, op.operation)


def fill_in_ids(value: Any, store: UploadStore) -> Any:
    """The variables with every Ref replaced by the id the store holds."""
    if isinstance(value, Ref):
        state = store.dataset_state(value.dataset_key)
        if value.kind == "dataset":
            found = state.dataset_id
        elif value.kind == "dictionary":
            dictionary = state.dictionaries.get(str(value.part))
            found = dictionary.resource_id if dictionary else None
        else:
            resource = state.resources.get((str(value.period), value.part))
            found = resource.resource_id if resource else None
        if not found:
            raise MissingIdError(f"no id yet for {value}")
        return found
    if isinstance(value, dict):
        return {key: fill_in_ids(item, store) for key, item in value.items()}
    if isinstance(value, list):
        return [fill_in_ids(item, store) for item in value]
    return value


@contextmanager
def _upload_file(op: Operation) -> Iterator[Path | None]:
    """The file to send: a checked file where it lies, a data dictionary written for the call."""
    if op.dictionary is None:
        yield op.file
        return
    with tempfile.TemporaryDirectory(prefix="cds-dictionary-") as folder:
        path = Path(folder) / op.dictionary.file_name
        path.write_bytes(op.dictionary.data)
        yield path


def _describe_columns(
    op: Operation,
    variables: dict[str, Any],
    spec: DatasetSpec,
    store: UploadStore,
    client: DataSpaceClient,
    now: datetime,
) -> None:
    resource_id, texts = variables["resource"], variables["columns"]
    answer = client.call(
        RESOURCE_SCHEMA, {"resourceId": resource_id}, organization=spec.organization
    )
    updates = [
        {"id": row_id, "description": texts[name], "format": _input_format(file_format)}
        for row_id, name, file_format in resource_schema(answer, resource_id)
        if name in texts
    ]
    if updates:
        data = client.call(
            op.document,
            {"input": {"resource": resource_id, "updates": updates}},
            organization=spec.organization,
        )
        check_object(data, op.operation)
    # Saved even when DataSpace built no table (it could not read the file): sending again
    # would change nothing until the file or the descriptions change.
    _save_columns_applied(store, spec.key, resource_id, columns_fingerprint(texts), now)


def _delete_dictionary(
    op: Operation,
    variables: dict[str, Any],
    spec: DatasetSpec,
    store: UploadStore,
    client: DataSpaceClient,
) -> None:
    resource_id = variables["resourceId"]
    try:
        check_deleted(
            client.call(op.document, variables, organization=spec.organization), resource_id
        )
    except DataSpaceRefusedError:
        # Refused because an earlier, interrupted attempt already deleted it? Then it is done.
        dataset_id = store.dataset_state(spec.key).dataset_id
        answer = client.call(
            DATASET_RESOURCES, {"datasetId": dataset_id}, organization=spec.organization
        )
        if resource_id in {rid for rid, _ in dataset_resources(answer)}:
            raise
    file_name = _dictionary_of(store, spec.key, resource_id)
    if file_name is not None:
        store.forget_dictionary(spec.key, file_name)


def _input_format(file_format: str) -> str:
    return file_format if file_format in SCHEMA_INPUT_FORMATS else "STRING"


def _save_columns_applied(
    store: UploadStore, key: str, resource_id: str, fingerprint: str, now: datetime
) -> None:
    slot = _slot_of(store, key, resource_id)
    if slot is not None:
        current = store.dataset_state(key).resources[slot]
        store.save_resource(key, slot, replace(current, columns_fp=fingerprint), now)
        return
    file_name = _dictionary_of(store, key, resource_id)
    if file_name is not None:
        current = store.dataset_state(key).dictionaries[file_name]
        store.save_dictionary(key, file_name, replace(current, columns_fp=fingerprint), now)


def _save_resource_update(
    op: Operation, variables: dict[str, Any], spec: DatasetSpec, store: UploadStore, now: datetime
) -> None:
    sent = variables["input"]
    slot = _slot_of(store, spec.key, sent["id"])
    if slot is None:
        _save_dictionary_update(op, sent, spec, store, now)
        return
    current = store.dataset_state(spec.key).resources[slot]
    if op.upload is not None:
        # A new file: DataSpace rebuilds its column table, so its descriptions must go again.
        file = op.upload
        updated = ResourceState(
            current.resource_id, file.sha256, sent.get("name", current.name), file.format, file.size
        )
    else:
        updated = replace(current, name=sent.get("name", current.name))
    store.save_resource(spec.key, slot, updated, now)
    named_new_upload = isinstance(op.variables["input"]["id"], Ref)
    if op.upload is not None or named_new_upload:
        store.mark_file(spec.key, slot, "uploaded", now)


def _save_dictionary_update(
    op: Operation, sent: dict[str, Any], spec: DatasetSpec, store: UploadStore, now: datetime
) -> None:
    file_name = _dictionary_of(store, spec.key, sent["id"])
    if file_name is None:
        return
    current = store.dataset_state(spec.key).dictionaries[file_name]
    updated = replace(current, name=sent.get("name", current.name))
    if op.dictionary is not None:
        dictionary = op.dictionary
        updated = ResourceState(
            current.resource_id, dictionary.sha256, updated.name, "CSV", dictionary.size
        )
    store.save_dictionary(spec.key, file_name, updated, now)


def _dictionary_of(store: UploadStore, key: str, resource_id: str) -> str | None:
    for file_name, resource in store.dataset_state(key).dictionaries.items():
        if resource.resource_id == resource_id:
            return file_name
    return None


def _slot_of(store: UploadStore, key: str, resource_id: str) -> Slot | None:
    for slot, resource in store.dataset_state(key).resources.items():
        if resource.resource_id == resource_id:
            return slot
    return None
