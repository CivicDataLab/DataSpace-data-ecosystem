"""
Reads DataSpace's answers to each mutation, turning a refusal hidden inside a successful
HTTP answer into DataSpaceRefusedError with DataSpace's own words.

DataSpace answers in three shapes (DataSpaceBackend main):
  - MutationResponse (addDataset, addUpdateDatasetMetadata): {success, errors, data};
  - the object or an OperationInfo with messages (updateDataset, updateFileResource,
    updateFileResourceSchema, publishDataset, unPublishDataset — strawberry_django's
    handle_django_errors);
  - a plain list (createFileResources), or true (deleteFileResource).
"""

from datetime import datetime
from typing import Any

from cds_uploader.graphql import DataSpaceRefusedError


def new_dataset_id(data: dict[str, Any]) -> str:
    payload = _mutation_response(data, "addDataset")
    dataset = payload.get("data") or {}
    if not dataset.get("id"):
        raise DataSpaceRefusedError("addDataset: the answer had no dataset id")
    return str(dataset["id"])


def check_mutation_response(data: dict[str, Any], field: str) -> None:
    _mutation_response(data, field)


def check_object(data: dict[str, Any], field: str) -> dict[str, Any]:
    """The object a handle_django_errors mutation returned, or its messages as a refusal."""
    payload = data.get(field)
    if not isinstance(payload, dict):
        raise DataSpaceRefusedError(f"{field}: no answer")
    if "messages" in payload:
        words = "; ".join(str(m.get("message")) for m in payload["messages"] if isinstance(m, dict))
        raise DataSpaceRefusedError(f"{field}: {words or 'refused'}")
    return payload


def created_resource_id(data: dict[str, Any]) -> str:
    created = data.get("createFileResources")
    if not isinstance(created, list) or not created or not created[0].get("id"):
        raise DataSpaceRefusedError("createFileResources: no resource was created")
    return str(created[0]["id"])


def draft_datasets(data: dict[str, Any]) -> list[tuple[str, str, datetime | None]]:
    """(id, title, created) for each dataset in a DraftDatasets answer."""
    return [
        (str(d["id"]), str(d.get("title") or ""), _when(d.get("created")))
        for d in data.get("datasets") or []
    ]


def dataset_status(data: dict[str, Any], dataset_id: str) -> str:
    """The status (DRAFT, PUBLISHED, ARCHIVED) in a DatasetStatus answer."""
    dataset = data.get("getDataset")
    if not isinstance(dataset, dict) or not dataset.get("status"):
        raise DataSpaceRefusedError(f"dataset {dataset_id} is no longer on DataSpace")
    return str(dataset["status"])


def dataset_resources(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(id, name) for each resource in a DatasetResources answer."""
    return [(str(r["id"]), str(r.get("name") or "")) for r in data.get("datasetResources") or []]


def resource_schema(data: dict[str, Any], resource_id: str) -> list[tuple[str, str, str]]:
    """(row id, column name, format) for each column in a ResourceSchema answer."""
    resource = data.get("resourceById")
    if not isinstance(resource, dict):
        raise DataSpaceRefusedError(f"resource {resource_id} is no longer on DataSpace")
    return [
        (str(row["id"]), str(row.get("fieldName") or ""), str(row.get("format") or ""))
        for row in resource.get("schema") or []
    ]


def check_deleted(data: dict[str, Any], resource_id: str) -> None:
    if data.get("deleteFileResource") is not True:
        raise DataSpaceRefusedError(f"deleteFileResource: {resource_id} was not deleted")


def _mutation_response(data: dict[str, Any], field: str) -> dict[str, Any]:
    payload = data.get(field)
    if not isinstance(payload, dict):
        raise DataSpaceRefusedError(f"{field}: no answer")
    if not payload.get("success"):
        errors = payload.get("errors") or {}
        words = list(errors.get("nonFieldErrors") or [])
        words += [
            f"{e.get('field')}: {', '.join(e.get('messages') or [])}"
            for e in errors.get("fieldErrors") or []
        ]
        raise DataSpaceRefusedError(f"{field}: {'; '.join(words) or 'refused'}")
    return payload


def _when(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None
