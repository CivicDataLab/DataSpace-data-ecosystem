"""
Where the uploader writes down each step as it happens (the runner's ledger on the server;
memory in tests and dry runs).

Before a call that creates something, the uploader notes that it is about to (a dataset's
"create started" time, or a resource slot's file being uploaded). If the process dies
before DataSpace's answer is saved, that note tells the next attempt to look on DataSpace
for what may already exist instead of creating it again.

Before unpublishing a dataset to edit it, the uploader notes that it must be published
again (`note_republish`); recording it as published (`set_published(..., True, ...)`)
clears that note.

A dataset another machine already put on DataSpace is written in with `adopt_dataset`: its
id, whether it is published, its resources and its data dictionaries, all in one step, and
only if this store has no id for it yet.

Data dictionaries are kept apart from the period resources, by file name: they belong to no
period. They are noted before upload and saved after, like resources, and forgotten once
deleted from DataSpace.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Protocol

from cds_uploader.state import DatasetState, ResourceState

Slot = tuple[str, str | None]


@dataclass(frozen=True)
class ExistingResource:
    """A resource found on DataSpace: its slot, what it is (fingerprint unknown), its file."""

    slot: Slot
    resource: ResourceState
    file_name: str


@dataclass(frozen=True)
class ExistingDictionary:
    """A data dictionary found on DataSpace: its file name and what it is (fingerprint unknown)."""

    file_name: str
    resource: ResourceState


@dataclass(frozen=True)
class PendingUpload:
    """A resource upload that was started but whose resource id was never saved."""

    file_name: str
    sha256: str
    size: int
    format: str


class UploadStore(Protocol):
    def dataset_state(self, key: str) -> DatasetState: ...
    def known_dataset_ids(self) -> set[str]: ...
    def create_started_at(self, key: str) -> datetime | None: ...
    def note_create_started(self, key: str, organization: str, now: datetime) -> None: ...
    def clear_create_started(self, key: str) -> None: ...
    def save_dataset_id(self, key: str, dataset_id: str, now: datetime) -> None: ...
    def save_metadata_applied(self, key: str, fingerprint: str, now: datetime) -> None: ...
    def set_published(self, key: str, published: bool, now: datetime) -> None: ...
    def note_republish(self, key: str, now: datetime) -> None: ...
    def adopt_dataset(
        self, key: str, organization: str, dataset_id: str, published: bool,
        resources: list[ExistingResource], now: datetime,
        dictionaries: tuple[ExistingDictionary, ...] = (),
    ) -> None: ...  # fmt: skip
    def pending_uploads(self, key: str) -> dict[Slot, PendingUpload]: ...
    def note_upload_started(
        self, key: str, slot: Slot, pending: PendingUpload, now: datetime
    ) -> None: ...
    def clear_upload_started(self, key: str, slot: Slot) -> None: ...
    def save_resource(
        self, key: str, slot: Slot, resource: ResourceState, now: datetime
    ) -> None: ...
    def mark_file(self, key: str, slot: Slot, status: str, now: datetime) -> None: ...
    def pending_dictionaries(self, key: str) -> dict[str, PendingUpload]: ...
    def note_dictionary_started(self, key: str, pending: PendingUpload, now: datetime) -> None: ...
    def clear_dictionary_started(self, key: str, file_name: str) -> None: ...
    def save_dictionary(
        self, key: str, file_name: str, resource: ResourceState, now: datetime
    ) -> None: ...
    def forget_dictionary(self, key: str, file_name: str) -> None: ...


@dataclass
class _Dataset:
    state: DatasetState = field(default_factory=DatasetState.new)
    create_started: datetime | None = None
    pending: dict[Slot, PendingUpload] = field(default_factory=dict)
    pending_dictionaries: dict[str, PendingUpload] = field(default_factory=dict)


class MemoryUploadStore:
    """An UploadStore kept in memory: for dry runs and tests."""

    def __init__(self) -> None:
        self.datasets: dict[str, _Dataset] = {}
        self.file_marks: dict[tuple[str, Slot], str] = {}

    def dataset_state(self, key: str) -> DatasetState:
        return self._get(key).state

    def known_dataset_ids(self) -> set[str]:
        return {d.state.dataset_id for d in self.datasets.values() if d.state.dataset_id}

    def create_started_at(self, key: str) -> datetime | None:
        return self._get(key).create_started

    def note_create_started(self, key: str, organization: str, now: datetime) -> None:
        self._get(key).create_started = now

    def clear_create_started(self, key: str) -> None:
        self._get(key).create_started = None

    def save_dataset_id(self, key: str, dataset_id: str, now: datetime) -> None:
        entry = self._get(key)
        entry.state = replace(entry.state, dataset_id=dataset_id)
        entry.create_started = None

    def save_metadata_applied(self, key: str, fingerprint: str, now: datetime) -> None:
        entry = self._get(key)
        entry.state = replace(entry.state, metadata_fingerprint=fingerprint)

    def set_published(self, key: str, published: bool, now: datetime) -> None:
        entry = self._get(key)
        republish = entry.state.republish and not published
        entry.state = replace(entry.state, published=published, republish=republish)

    def note_republish(self, key: str, now: datetime) -> None:
        entry = self._get(key)
        entry.state = replace(entry.state, republish=True)

    def adopt_dataset(
        self, key: str, organization: str, dataset_id: str, published: bool,
        resources: list[ExistingResource], now: datetime,
        dictionaries: tuple[ExistingDictionary, ...] = (),
    ) -> None:  # fmt: skip
        entry = self._get(key)
        if entry.state.dataset_id is not None:
            return
        found = {item.slot: item.resource for item in resources}
        found_dictionaries = {item.file_name: item.resource for item in dictionaries}
        entry.state = replace(
            entry.state, dataset_id=dataset_id, published=published,
            resources={**found, **entry.state.resources},
            dictionaries={**found_dictionaries, **entry.state.dictionaries},
        )  # fmt: skip
        entry.create_started = None

    def pending_uploads(self, key: str) -> dict[Slot, PendingUpload]:
        return dict(self._get(key).pending)

    def note_upload_started(
        self, key: str, slot: Slot, pending: PendingUpload, now: datetime
    ) -> None:
        self._get(key).pending[slot] = pending

    def clear_upload_started(self, key: str, slot: Slot) -> None:
        self._get(key).pending.pop(slot, None)

    def save_resource(self, key: str, slot: Slot, resource: ResourceState, now: datetime) -> None:
        entry = self._get(key)
        entry.state = replace(entry.state, resources={**entry.state.resources, slot: resource})
        entry.pending.pop(slot, None)

    def mark_file(self, key: str, slot: Slot, status: str, now: datetime) -> None:
        self.file_marks[(key, slot)] = status

    def pending_dictionaries(self, key: str) -> dict[str, PendingUpload]:
        return dict(self._get(key).pending_dictionaries)

    def note_dictionary_started(self, key: str, pending: PendingUpload, now: datetime) -> None:
        self._get(key).pending_dictionaries[pending.file_name] = pending

    def clear_dictionary_started(self, key: str, file_name: str) -> None:
        self._get(key).pending_dictionaries.pop(file_name, None)

    def save_dictionary(
        self, key: str, file_name: str, resource: ResourceState, now: datetime
    ) -> None:
        entry = self._get(key)
        dictionaries = {**entry.state.dictionaries, file_name: resource}
        entry.state = replace(entry.state, dictionaries=dictionaries)
        entry.pending_dictionaries.pop(file_name, None)

    def forget_dictionary(self, key: str, file_name: str) -> None:
        entry = self._get(key)
        dictionaries = {n: r for n, r in entry.state.dictionaries.items() if n != file_name}
        entry.state = replace(entry.state, dictionaries=dictionaries)

    def _get(self, key: str) -> _Dataset:
        return self.datasets.setdefault(key, _Dataset())
