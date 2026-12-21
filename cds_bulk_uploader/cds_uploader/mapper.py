"""
plan_dataset — the ordered DataSpace calls that make one dataset look like its spec.

It compares the wanted DatasetSpec and the checked files with what the ledger says DataSpace
already has, and plans only what is needed (the plan's "Calls for each case" table):

  New dataset          addDataset; updateDataset (title, description, tags, licence, access);
                       addUpdateDatasetMetadata (every metadata item, sectors, geographies,
                       licence, access); per file createFileResources then updateFileResource
                       (name, description). It is left as a draft: a person checks it on
                       DataSpace and publishes it there.
  New period           createFileResources, updateFileResource. If DataSpace refuses changes
                       to published datasets (unpublish_for_resource_changes), these need a
                       draft, like a metadata change.
  New file, same slot  updateFileResource with the new file; DataSpace keeps the old version.
  Same file again      nothing — the fingerprints match.
  Metadata change      updateDataset, addUpdateDatasetMetadata, any resource renames — edits
                       DataSpace allows only on drafts. A dataset a person has published is
                       wrapped in unPublishDataset … publishDataset; a draft stays a draft.
  Column descriptions  updateFileResourceSchema after every new or replaced CSV, XLS, XLSX or
                       JSON file (DataSpace builds a column table for those), and for a known
                       one whose descriptions changed — a resource edit, so a published dataset
                       stays published.
  Data dictionaries    each one new → createFileResources, updateFileResource (its name),
                       updateFileResourceSchema (its own columns); changed → updateFileResource
                       with the new file; no longer wanted → deleteFileResource. They are kept
                       apart from the period resources, by file name.

Rules it always follows:
  - licence and access type go in both updateDataset and addUpdateDatasetMetadata, and
    previewEnabled in every resource update, because DataSpace resets what is left out;
  - the complete metadata list is sent every time, because DataSpace replaces it whole;
  - one file per call; files over the upload limit are held for a person to upload;
  - a dataset is never created or published with no resources;
  - the uploader never publishes a dataset a person has not published: it only publishes
    again a dataset it took back to draft to edit, even after a crash (`republish`).

`needs_draft` on the plan says the edits need a draft, so the caller can first ask DataSpace
whether a person has published the dataset since (the ledger cannot know) and plan again.

It is pure: same inputs, same calls, in the same order.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from cds_toolkit.periods import parse_canonical
from cds_uploader.operations import Operation, Ref
from cds_uploader.specs import DatasetSpec, DictionarySpec, FileSpec, columns_fingerprint
from cds_uploader.state import DatasetState, ResourceState

MB = 1024 * 1024
DEFAULT_MAX_UPLOAD_BYTES = 50 * MB
PREVIEWABLE_FORMATS = {"CSV", "XLSX", "XLS"}
# The formats DataSpace builds a column table for (DataSpaceBackend's data indexing).
TABLE_FORMATS = {"CSV", "XLSX", "XLS", "JSON"}


@dataclass
class DatasetPlan:
    """The calls for one dataset, and what happens to each of its files."""

    dataset_key: str
    operations: list[Operation] = field(default_factory=list)
    new: list[FileSpec] = field(default_factory=list)
    replaced: list[FileSpec] = field(default_factory=list)
    unchanged: list[FileSpec] = field(default_factory=list)
    held: list[FileSpec] = field(default_factory=list)
    needs_draft: bool = False
    dictionaries: list[tuple[DictionarySpec, str]] = field(default_factory=list)
    removed_dictionaries: list[str] = field(default_factory=list)


def plan_dataset(
    spec: DatasetSpec,
    files: list[FileSpec],
    state: DatasetState,
    *,
    unpublish_for_resource_changes: bool = False,
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> DatasetPlan:
    """The calls that bring one dataset on DataSpace in line with `spec` and `files`."""
    ordered = sorted(files, key=lambda f: (parse_canonical(f.period), f.part or ""))
    held = [f for f in ordered if f.size > max_upload_bytes]
    uploadable = [f for f in ordered if f.size <= max_upload_bytes]
    new = [f for f in uploadable if f.slot not in state.resources]
    known = [f for f in uploadable if f.slot in state.resources]
    replaced = [f for f in known if not state.resources[f.slot].holds(f.sha256, f.size)]
    unchanged = [f for f in known if state.resources[f.slot].holds(f.sha256, f.size)]
    plan = DatasetPlan(spec.key, new=new, replaced=replaced, unchanged=unchanged, held=held)

    if state.dataset_id is None:
        if new:
            plan.operations = [
                _add_dataset(spec),
                _update_dataset(spec),
                _update_metadata(spec),
                *[op for f in new for op in _upload(spec, f)],
                *_dictionary_calls(spec, state, plan),
            ]
        return plan

    metadata_changed = state.metadata_fingerprint != spec.fingerprint()
    replaced_slots = {f.slot for f in replaced}
    unchanged_files = {f.slot: f for f in unchanged}
    renames = [
        _rename(spec, slot, resource, unchanged_files.get(slot))
        for slot, resource in sorted(
            state.resources.items(), key=lambda item: (item[0][0], item[0][1] or "")
        )
        if slot not in replaced_slots and _display_name(spec, slot) != resource.name
    ]
    resource_calls = [op for f in new for op in _upload(spec, f)]
    resource_calls += [op for f in replaced for op in _replace(spec, f, state.resources[f.slot])]
    resource_calls += renames + _column_updates(spec, state, replaced_slots)
    resource_calls += _dictionary_calls(spec, state, plan)
    plan.needs_draft = metadata_changed or (bool(resource_calls) and unpublish_for_resource_changes)
    unpublish = plan.needs_draft and state.published

    operations: list[Operation] = [_unpublish(spec)] if unpublish else []
    if metadata_changed:
        operations += [_update_dataset(spec), _update_metadata(spec)]
    operations += resource_calls
    has_resources = bool(state.resources) or bool(new)
    if has_resources and (unpublish or state.republish):
        operations.append(_publish(spec))
    plan.operations = operations
    return plan


def _dataset_ref(spec: DatasetSpec) -> Ref:
    return Ref("dataset", spec.key)


def _add_dataset(spec: DatasetSpec) -> Operation:
    return Operation("addDataset", "Create the dataset (a draft)", spec.key, {}, repeatable=False)


def _update_dataset(spec: DatasetSpec) -> Operation:
    variables = {
        "input": {
            "dataset": _dataset_ref(spec),
            "title": spec.title,
            "description": spec.description,
            "tags": spec.tags,
            "license": spec.license,
            "accessType": spec.access_type,
        }
    }
    return Operation(
        "updateDataset", "Set the title, description, tags, licence and access", spec.key, variables
    )


def _update_metadata(spec: DatasetSpec) -> Operation:
    variables = {
        "input": {
            "dataset": _dataset_ref(spec),
            "metadata": [{"id": entry.id, "value": entry.value} for entry in spec.metadata],
            "sectors": [sector.id for sector in spec.sectors],
            "geographies": [geography.id for geography in spec.geographies],
            "license": spec.license,
            "accessType": spec.access_type,
        }
    }
    return Operation(
        "addUpdateDatasetMetadata",
        "Set every metadata item, the sectors and geographies, licence and access",
        spec.key,
        variables,
    )


def _upload(spec: DatasetSpec, file: FileSpec) -> list[Operation]:
    resource = Ref("resource", spec.key, file.period, file.part)
    create = Operation(
        "createFileResources",
        f"Upload {file.file_name} as a new resource",
        spec.key,
        {"input": {"dataset": _dataset_ref(spec), "files": [None]}},
        upload=file,
        file_variable="variables.input.files.0",
        repeatable=False,
    )
    describe = Operation(
        "updateFileResource",
        f"Name the {file.period_label} resource",
        spec.key,
        {"input": {"id": resource, **_resource_fields(spec, file)}},
    )
    return [create, describe, *_describe_columns(spec, file, resource)]


def _replace(spec: DatasetSpec, file: FileSpec, resource: ResourceState) -> list[Operation]:
    replace = Operation(
        "updateFileResource",
        f"Replace the {file.period_label} file with {file.file_name} "
        "(DataSpace keeps the old version)",
        spec.key,
        {"input": {"id": resource.resource_id, "file": None, **_resource_fields(spec, file)}},
        upload=file,
        file_variable="variables.input.file",
        # Sent again after an unclear timeout, DataSpace would store one more version.
        repeatable=False,
    )
    # DataSpace rebuilds the column table for the new file: describe it again.
    return [replace, *_describe_columns(spec, file, resource.resource_id)]


def _describe_columns(spec: DatasetSpec, file: FileSpec, resource: str | Ref) -> list[Operation]:
    texts = spec.column_texts(file.period)
    if file.format not in TABLE_FORMATS or not texts:
        return []
    return [_describe(spec, resource, texts, f"the {file.period_label} resource")]


def _column_updates(
    spec: DatasetSpec, state: DatasetState, replaced_slots: set[tuple[str, str | None]]
) -> list[Operation]:
    """Describes the columns again on known resources whose descriptions changed."""
    operations = []
    for slot, resource in sorted(state.resources.items(), key=lambda i: (i[0][0], i[0][1] or "")):
        texts = spec.column_texts(slot[0])
        if (
            slot not in replaced_slots
            and resource.format in TABLE_FORMATS
            and texts
            and resource.columns_fp != columns_fingerprint(texts)
        ):
            label = f"the {parse_canonical(slot[0]).label} resource"
            operations.append(_describe(spec, resource.resource_id, texts, label))
    return operations


def _describe(
    spec: DatasetSpec, resource: str | Ref, texts: dict[str, str], label: str
) -> Operation:
    return Operation(
        "updateFileResourceSchema",
        f"Describe the {len(texts)} columns of {label} (DataSpace's column ids are read first)",
        spec.key,
        {"resource": resource, "columns": texts},
    )


def _dictionary_calls(spec: DatasetSpec, state: DatasetState, plan: DatasetPlan) -> list[Operation]:
    """Uploads new data dictionaries, replaces changed ones and deletes ones no longer wanted."""
    operations: list[Operation] = []
    for dictionary in spec.dictionaries:
        known = state.dictionaries.get(dictionary.file_name)
        if known is None:
            plan.dictionaries.append((dictionary, "new"))
            ref = Ref("dictionary", spec.key, part=dictionary.file_name)
            operations += _add_dictionary(spec, dictionary, ref)
        elif not known.holds(dictionary.sha256, dictionary.size):
            plan.dictionaries.append((dictionary, "new version"))
            operations += _replace_dictionary(spec, dictionary, known)
        else:
            plan.dictionaries.append((dictionary, "unchanged"))
            if known.name != dictionary.display_name:
                # Naming was cut short (a crash after the upload): name it now.
                operations.append(
                    Operation(
                        "updateFileResource",
                        f"Name the {dictionary.display_name} resource",
                        spec.key,
                        {
                            "input": {
                                "id": known.resource_id,
                                **_dictionary_fields(spec, dictionary),
                            }
                        },
                    )
                )
            if known.columns_fp != columns_fingerprint(dictionary.columns):
                label = f"the {dictionary.display_name} resource"
                operations.append(_describe(spec, known.resource_id, dictionary.columns, label))
    wanted = {dictionary.file_name for dictionary in spec.dictionaries}
    for file_name, known in sorted(state.dictionaries.items()):
        if file_name not in wanted:
            plan.removed_dictionaries.append(file_name)
            operations.append(
                Operation(
                    "deleteFileResource",
                    f"Delete {file_name}, a data dictionary the columns no longer need",
                    spec.key,
                    {"resourceId": known.resource_id},
                )
            )
    return operations


def _add_dictionary(spec: DatasetSpec, dictionary: DictionarySpec, ref: Ref) -> list[Operation]:
    create = Operation(
        "createFileResources",
        f"Upload {dictionary.file_name}, the data dictionary, as a new resource",
        spec.key,
        {"input": {"dataset": _dataset_ref(spec), "files": [None]}},
        dictionary=dictionary,
        file_variable="variables.input.files.0",
        repeatable=False,
    )
    name = Operation(
        "updateFileResource",
        f"Name the {dictionary.display_name} resource",
        spec.key,
        {"input": {"id": ref, **_dictionary_fields(spec, dictionary)}},
    )
    label = f"the {dictionary.display_name} resource"
    return [create, name, _describe(spec, ref, dictionary.columns, label)]


def _replace_dictionary(
    spec: DatasetSpec, dictionary: DictionarySpec, known: ResourceState
) -> list[Operation]:
    replace = Operation(
        "updateFileResource",
        f"Replace the {dictionary.display_name} with {dictionary.file_name} "
        "(DataSpace keeps the old version)",
        spec.key,
        {"input": {"id": known.resource_id, "file": None, **_dictionary_fields(spec, dictionary)}},
        dictionary=dictionary,
        file_variable="variables.input.file",
        repeatable=False,
    )
    label = f"the {dictionary.display_name} resource"
    return [replace, _describe(spec, known.resource_id, dictionary.columns, label)]


def _dictionary_fields(spec: DatasetSpec, dictionary: DictionarySpec) -> dict[str, Any]:
    return {
        "name": dictionary.display_name,
        "description": (
            f"What each column of {spec.title} holds: its type, unit, allowed values and "
            "whether it identifies a row."
        ),
        "previewEnabled": True,
    }


def _rename(
    spec: DatasetSpec, slot: tuple[str, str | None], resource: ResourceState, file: FileSpec | None
) -> Operation:
    if file is not None:
        # The file is at hand (e.g. naming was cut short by a crash): send the full details.
        variables = {"input": {"id": resource.resource_id, **_resource_fields(spec, file)}}
        return Operation(
            "updateFileResource", f"Name the {file.period_label} resource", spec.key, variables
        )
    name = _display_name(spec, slot)
    variables = {
        "input": {
            "id": resource.resource_id,
            "name": name,
            "previewEnabled": resource.format in PREVIEWABLE_FORMATS,
        }
    }
    return Operation("updateFileResource", f"Rename a resource to '{name}'", spec.key, variables)


def _resource_fields(spec: DatasetSpec, file: FileSpec) -> dict[str, Any]:
    part = f", {file.part}" if file.part else ""
    return {
        "name": spec.resource_display_name(file.period_label, file.part),
        "description": f"{spec.title}, {file.period_label}{part}. Source file: {file.source_url}",
        "previewEnabled": file.format in PREVIEWABLE_FORMATS,
    }


def _display_name(spec: DatasetSpec, slot: tuple[str, str | None]) -> str:
    period, part = slot
    return spec.resource_display_name(parse_canonical(period).label, part)


def _publish(spec: DatasetSpec) -> Operation:
    return Operation(
        "publishDataset",
        "Publish the dataset again after editing",
        spec.key,
        {"datasetId": _dataset_ref(spec)},
    )


def _unpublish(spec: DatasetSpec) -> Operation:
    return Operation(
        "unPublishDataset",
        "Unpublish while editing (DataSpace edits only drafts)",
        spec.key,
        {"datasetId": _dataset_ref(spec)},
    )


def plan_datasets(
    specs: list[DatasetSpec],
    files: list[FileSpec],
    state_of: Callable[[str], DatasetState],
    *,
    unpublish_for_resource_changes: bool = False,
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
) -> list[tuple[DatasetSpec, DatasetPlan]]:
    """plan_dataset for every dataset of one scraper, each with its own files and state."""
    return [
        (
            spec,
            plan_dataset(
                spec,
                [f for f in files if f.dataset_key == spec.key],
                state_of(spec.key),
                unpublish_for_resource_changes=unpublish_for_resource_changes,
                max_upload_bytes=max_upload_bytes,
            ),
        )
        for spec in specs
    ]
