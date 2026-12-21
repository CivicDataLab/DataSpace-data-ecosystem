"""
An in-memory DataSpace that answers the uploader's GraphQL the way DataSpaceBackend's main
branch does (same answer shapes, same "drafts only" rules), and can be made to fail at any
call — before DataSpace acts, or after it acted but before the answer arrives.

New drafts are stamped with `now()`. Tests that run the uploader on a fixed clock must pass the
same clock: crash recovery only adopts drafts created within a day of the upload starting.

Like DataSpace, it builds a column table for every CSV, XLS, XLSX and JSON file it receives
(rows described "Description of column <name>"), rebuilds it with new row ids when a file is
replaced or a column's format changes, and keeps the descriptions of columns whose names
still match.
"""

import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cds_runner.columns import TABULAR_FORMATS, read_columns
from cds_uploader.graphql import DataSpaceRefusedError, UnsureWriteError


class SimulatedCrash(Exception):
    """The uploader's process died here."""


@dataclass
class FakeDataset:
    id: str
    organization: str
    title: str
    created: str
    status: str = "DRAFT"
    description: str = ""
    tags: list[str] = field(default_factory=list)
    license: str = "CC_BY_4_0_ATTRIBUTION"
    access_type: str = "PUBLIC"
    metadata: list[dict[str, str]] = field(default_factory=list)
    sectors: list[str] = field(default_factory=list)
    geographies: list[int] = field(default_factory=list)


@dataclass
class FakeResource:
    id: str
    dataset_id: str
    name: str
    versions: list[bytes]
    file_name: str = ""
    description: str = ""
    preview_enabled: bool = False
    schema: list[dict[str, str]] = field(default_factory=list)

    def described(self) -> dict[str, str]:
        """Column name → description, as DataSpace's dataset page shows them."""
        return {row["fieldName"]: row["description"] for row in self.schema}


class FakeDataSpace:
    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self.datasets: dict[str, FakeDataset] = {}
        self.resources: dict[str, FakeResource] = {}
        self.calls: list[str] = []
        self._ids = itertools.count(1)
        self.fail_at: int | None = None
        self.fail_how: str = "after"
        # Metadata item id → label, for the OrganizationDatasets answer (add_listing sets it).
        self.labels: dict[str, str] = {}

    def fail(self, call_number: int, how: str) -> None:
        """Make call number `call_number` fail: 'before' DataSpace acts, 'after', or 'unsure'."""
        self.fail_at, self.fail_how = call_number, how

    def call(
        self,
        document: str,
        variables: dict[str, Any],
        *,
        organization: str | None = None,
        repeatable: bool = True,
        file: Path | None = None,
        file_variable: str | None = None,
    ) -> dict[str, Any]:
        name = re.search(r"(?:query|mutation)\s+(\w+)", document)
        operation = name.group(1) if name else "?"
        self.calls.append(operation)
        failing = self.fail_at == len(self.calls)
        if failing and self.fail_how == "before":
            raise SimulatedCrash(f"before {operation}")
        answer = getattr(self, f"_{operation}")(
            variables.get("input"), variables, organization, file
        )
        if failing:
            raise (
                SimulatedCrash(f"after {operation}")
                if self.fail_how == "after"
                else UnsureWriteError(operation)
            )
        return answer

    def data_resources(self) -> list[FakeResource]:
        """The resources holding data files, leaving out data dictionaries."""
        return [r for r in self.resources.values() if "_dictionary" not in r.file_name]

    def dictionaries(self) -> list[FakeResource]:
        return [r for r in self.resources.values() if "_dictionary" in r.file_name]

    def mutations(self) -> list[str]:
        queries = (
            "DraftDatasets", "DatasetResources", "DatasetStatus", "OrganizationDatasets",
            "ResourceSchema",
        )  # fmt: skip
        return [c for c in self.calls if c not in queries]

    # Mutations ---------------------------------------------------------------------------

    def _AddDataset(
        self, _input: Any, _variables: Any, organization: str | None, _file: Any
    ) -> dict[str, Any]:
        dataset_id = f"d-{next(self._ids)}"
        now = self._now()
        self.datasets[dataset_id] = FakeDataset(
            dataset_id,
            organization or "",
            f"New dataset {now:%d %b %Y - %H:%M:%S}",
            now.isoformat(),
        )
        return {"addDataset": {"success": True, "errors": None, "data": {"id": dataset_id}}}

    def _UpdateDataset(self, data: dict[str, Any], *_: Any) -> dict[str, Any]:
        dataset = self._draft(data["dataset"], "updateDataset")
        dataset.title, dataset.description, dataset.tags = (
            data["title"],
            data["description"],
            data["tags"],
        )
        dataset.license, dataset.access_type = data["license"], data["accessType"]
        return {"updateDataset": {"id": dataset.id}}

    def _AddUpdateDatasetMetadata(self, data: dict[str, Any], *_: Any) -> dict[str, Any]:
        dataset = self.datasets[data["dataset"]]
        if dataset.status != "DRAFT":
            message = f"Dataset with ID {dataset.id} is not in draft status."
            return {
                "addUpdateDatasetMetadata": {
                    "success": False,
                    "errors": {"nonFieldErrors": [message]},
                    "data": None,
                }
            }
        dataset.metadata, dataset.sectors, dataset.geographies = (
            data["metadata"],
            data["sectors"],
            data["geographies"],
        )
        dataset.license, dataset.access_type = data["license"], data["accessType"]
        return {
            "addUpdateDatasetMetadata": {
                "success": True,
                "errors": None,
                "data": {"id": dataset.id},
            }
        }

    def _CreateFileResources(
        self, data: dict[str, Any], _v: Any, _o: Any, file: Path | None
    ) -> dict[str, Any]:
        assert file is not None
        resource_id = f"r-{next(self._ids)}"
        resource = FakeResource(
            resource_id, data["dataset"], file.name, [file.read_bytes()], file_name=file.name
        )
        self.resources[resource_id] = resource
        self._index(resource, file)
        return {"createFileResources": [{"id": resource_id, "name": file.name}]}

    def _UpdateFileResource(
        self, data: dict[str, Any], _v: Any, _o: Any, file: Path | None
    ) -> dict[str, Any]:
        resource = self.resources[data["id"]]
        resource.name = data.get("name") or resource.name
        resource.description = data.get("description", resource.description)
        resource.preview_enabled = data["previewEnabled"]
        if file is not None:
            resource.versions.append(file.read_bytes())
            self._index(resource, file)
        return {"updateFileResource": {"id": resource.id, "name": resource.name}}

    def _UpdateFileResourceSchema(self, data: dict[str, Any], *_: Any) -> dict[str, Any]:
        resource = self.resources[data["resource"]]
        rebuild = False
        for update in data["updates"]:
            row = next((r for r in resource.schema if r["id"] == update["id"]), None)
            if row is None:
                continue  # DataSpace skips ids it does not know
            row["description"] = update["description"]
            rebuild |= row["format"] != update["format"]
        if rebuild:
            # A changed format makes DataSpace index the file again: new ids, descriptions kept.
            resource.schema = [row | {"id": f"s-{next(self._ids)}"} for row in resource.schema]
        return {"updateFileResourceSchema": {"id": resource.id}}

    def _DeleteFileResource(
        self, _input: Any, variables: dict[str, Any], *_: Any
    ) -> dict[str, Any]:
        if self.resources.pop(variables["resourceId"], None) is None:
            raise DataSpaceRefusedError("Resource matching query does not exist.")
        return {"deleteFileResource": True}

    def _PublishDataset(self, _input: Any, variables: dict[str, Any], *_: Any) -> dict[str, Any]:
        self.datasets[variables["datasetId"]].status = "PUBLISHED"
        return {"publishDataset": {"id": variables["datasetId"], "status": "PUBLISHED"}}

    def _UnPublishDataset(self, _input: Any, variables: dict[str, Any], *_: Any) -> dict[str, Any]:
        self.datasets[variables["datasetId"]].status = "DRAFT"
        return {"unPublishDataset": {"id": variables["datasetId"], "status": "DRAFT"}}

    # Queries -----------------------------------------------------------------------------

    def _DraftDatasets(
        self, _input: Any, _variables: Any, organization: str | None, _file: Any
    ) -> dict[str, Any]:
        drafts = [
            d
            for d in self.datasets.values()
            if d.status == "DRAFT" and d.organization == organization
        ]
        return {"datasets": [{"id": d.id, "title": d.title, "created": d.created} for d in drafts]}

    def _DatasetStatus(self, _input: Any, variables: dict[str, Any], *_: Any) -> dict[str, Any]:
        dataset = self.datasets.get(variables["datasetId"])
        return {"getDataset": {"id": dataset.id, "status": dataset.status} if dataset else None}

    def _ResourceSchema(self, _input: Any, variables: dict[str, Any], *_: Any) -> dict[str, Any]:
        resource = self.resources.get(variables["resourceId"])
        if resource is None:
            return {"resourceById": None}
        rows = [{k: row[k] for k in ("id", "fieldName", "format")} for row in resource.schema]
        return {"resourceById": {"id": resource.id, "schema": rows}}

    def _DatasetResources(self, _input: Any, variables: dict[str, Any], *_: Any) -> dict[str, Any]:
        owned = [r for r in self.resources.values() if r.dataset_id == variables["datasetId"]]
        return {"datasetResources": [{"id": r.id, "name": r.name} for r in owned]}

    def _OrganizationDatasets(
        self, _input: Any, variables: dict[str, Any], organization: str | None, _file: Any
    ) -> dict[str, Any]:
        offset, limit = variables["pagination"]["offset"], variables["pagination"]["limit"]
        owned = [d for d in self.datasets.values() if d.organization == organization][
            offset : offset + limit
        ]
        return {
            "datasets": [
                {
                    "id": d.id,
                    "status": d.status,
                    "metadata": [
                        {
                            "metadataItem": {"label": self.labels.get(m["id"], "")},
                            "value": m["value"],
                        }
                        for m in d.metadata
                    ],
                    "resources": [
                        {
                            "id": r.id,
                            "name": r.name,
                            "fileDetails": {
                                "file": {"name": f"resources/{r.id}/{r.file_name}"},
                                "size": len(r.versions[-1]),
                                "format": "XLSX",
                            },
                        }
                        for r in self.resources.values()
                        if r.dataset_id == d.id
                    ],
                }
                for d in owned
            ]
        }

    def _index(self, resource: FakeResource, file: Path) -> None:
        file_format = file.suffix.lstrip(".").upper()
        if file_format not in TABULAR_FORMATS:
            return
        header = read_columns(file, file_format)
        kept = resource.described()
        resource.schema = [
            {
                "id": f"s-{next(self._ids)}",
                "fieldName": name,
                "format": "STRING",
                "description": kept.get(name, f"Description of column {name}"),
            }
            for name in header.names
        ]

    def _draft(self, dataset_id: str, operation: str) -> FakeDataset:
        dataset = self.datasets[dataset_id]
        if dataset.status != "DRAFT":
            raise DataSpaceRefusedError(
                f"{operation}: Dataset with ID {dataset_id} is not in draft status."
            )
        return dataset


def add_listing(fake: FakeDataSpace, labels: dict[str, str]) -> None:
    """Names the metadata items in the fake's OrganizationDatasets answer by `labels`."""
    fake.labels = labels
