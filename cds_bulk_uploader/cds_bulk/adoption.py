"""
adopt_existing_datasets — takes over datasets already on DataSpace, so an upload never creates a
dataset twice.

Each machine's store knows only what that machine uploaded. A colleague may have uploaded
the same workbook, or this machine's store may have been lost. So before an upload, if any
dataset about to receive files is unknown to the store (no id, and no create under way, which
crash recovery handles), the organisation's datasets are read once, and each whose "Source
identifier" reads <prefix>/<project>/<dataset key> is matched:

  one match     its id, whether it is published, its resources (placed by their file name,
                <key>_<period>[_<part>].<ext>; fingerprints unknown, so a file of the same size
                counts as unchanged) and its data dictionaries are written to the store;
  two or more   the dataset is held back, naming the ids, for a person to delete the extras;
  none          it is new, and will be created unless the organisation already has a dataset
                with the same title (case and spacing aside), uploaded by hand on DataSpace's
                website, by the scrapers or from another workbook. Then it is held back,
                naming that dataset: cds-bulk uploads datasets for the first time, and a
                second copy of one already there would only have to be deleted by hand.

If DataSpace can't be read, the unknown datasets are held back rather than risk a copy.

Ported from DataSpace-Scrapers' cds_runner/adoption.py and the recognising half of its
rebuild.py, with our own source-identifier prefix, and a listing that reads each title too.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

import structlog

from cds_runner.dictionary import is_dictionary_file
from cds_toolkit.periods import PeriodError, parse_canonical
from cds_uploader.graphql import DataSpaceClient, DataSpaceRefusedError, DataSpaceUnavailableError
from cds_uploader.listing import MAX_PAGES, ListingTooLongError
from cds_uploader.queries import PAGE_SIZE
from cds_uploader.specs import DatasetSpec, FileSpec
from cds_uploader.state import ResourceState
from cds_uploader.store import ExistingDictionary, ExistingResource, UploadStore

logger = structlog.get_logger(__name__)

# A refused sign-in is not caught here: it stops the whole upload (cds_bulk.flows).
UNREADABLE = (DataSpaceRefusedError, DataSpaceUnavailableError)
KEBAB = r"[a-z0-9]+(?:-[a-z0-9]+)*"

# DataSpace-Scrapers' listing (cds_uploader/queries.py ORGANIZATION_DATASETS), with each
# dataset's title. Same operation name, read the same way (cds_uploader/listing.py).
ORGANIZATION_DATASETS = """
query OrganizationDatasets($pagination: OffsetPaginationInput) {
  datasets(order: {created: ASC}, pagination: $pagination) {
    id
    title
    status
    metadata { metadataItem { label } value }
    resources { id name fileDetails { file { name } size format } }
  }
}
"""


@dataclass(frozen=True)
class FoundResource:
    period: str
    part: str | None
    resource_id: str
    name: str
    file_name: str
    size: int
    format: str


@dataclass(frozen=True)
class FoundDictionary:
    file_name: str
    resource_id: str
    name: str
    size: int


@dataclass(frozen=True)
class FoundDataset:
    project: str
    dataset_key: str
    dataset_id: str
    published: bool
    resources: list[FoundResource]
    dictionaries: list[FoundDictionary] = field(default_factory=list)


def adopt_existing_datasets(
    specs: list[DatasetSpec],
    files: list[FileSpec],
    store: UploadStore,
    client: DataSpaceClient,
    identifier_label: str,
    identifier_prefix: str,
    now: datetime,
) -> dict[str, str]:
    """Adopts what DataSpace already has; returns the dataset keys to hold back, with why."""
    with_files = {file.dataset_key for file in files}
    unknown = {
        spec.key: spec
        for spec in specs
        if spec.key in with_files
        and store.dataset_state(spec.key).dataset_id is None
        and store.create_started_at(spec.key) is None
    }
    if not unknown:
        return {}
    first = next(iter(unknown.values()))
    try:
        listed = read_organization(client, first.organization)
    except UNREADABLE as exc:
        reason = f"could not check DataSpace for a copy uploaded elsewhere: {exc}"
        return dict.fromkeys(unknown, reason)

    matches: dict[str, list[FoundDataset]] = {}
    for raw in listed:
        found = recognise_dataset(raw, identifier_label, identifier_prefix)
        if found is not None and found.project == first.scraper_id and found.dataset_key in unknown:
            matches.setdefault(found.dataset_key, []).append(found)

    held: dict[str, str] = {}
    for key, found_list in matches.items():
        if len(found_list) > 1:
            ids = ", ".join(found.dataset_id for found in found_list)
            held[key] = (
                f"DataSpace has {len(found_list)} datasets for this one ({ids}); delete the "
                "extras on DataSpace and upload again"
            )
            continue
        found = found_list[0]
        resources = [
            ExistingResource(
                (item.period, item.part),
                ResourceState(item.resource_id, "", item.name, item.format, item.size),
                item.file_name,
            )
            for item in found.resources
        ]
        dictionaries = tuple(
            ExistingDictionary(d.file_name, ResourceState(d.resource_id, "", d.name, "CSV", d.size))
            for d in found.dictionaries
        )
        store.adopt_dataset(
            key, first.organization, found.dataset_id, found.published, resources, now,
            dictionaries,
        )  # fmt: skip
        logger.info("adopted a dataset already on DataSpace", dataset=key, resources=len(resources))

    titled: dict[str, list[dict[str, Any]]] = {}
    for raw in listed:
        if raw.get("title"):
            titled.setdefault(same_title(str(raw["title"])), []).append(raw)
    for key, spec in unknown.items():
        clashes = titled.get(same_title(spec.title), []) if key not in matches else []
        if clashes:
            held[key] = _title_clash(clashes)
    return held


def read_organization(client: DataSpaceClient, organization: str) -> list[dict[str, Any]]:
    """Every dataset of the organisation, with its title, oldest first (one call a page)."""
    datasets: dict[str, dict[str, Any]] = {}
    for page in range(MAX_PAGES):
        variables = {"pagination": {"offset": page * PAGE_SIZE, "limit": PAGE_SIZE}}
        answer = client.call(ORGANIZATION_DATASETS, variables, organization=organization)
        batch = answer.get("datasets") or []
        for dataset in batch:
            datasets.setdefault(str(dataset["id"]), dataset)
        if len(batch) < PAGE_SIZE:
            return list(datasets.values())
    raise ListingTooLongError(
        f"the organisation {organization} has more than {MAX_PAGES} pages of {PAGE_SIZE} datasets, "
        "more than the listing reads"
    )


def same_title(title: str) -> str:
    """How titles are compared: case and spacing aside."""
    return " ".join(title.casefold().split())


def _title_clash(clashes: list[dict[str, Any]]) -> str:
    described = ", ".join(
        f"{raw['id']} ({str(raw.get('status') or 'unknown status').lower()})" for raw in clashes
    )
    return (
        f"DataSpace already has a dataset titled '{clashes[0]['title']}': {described}. If it holds "
        "this data, take this dataset out of the workbook; if not, give this one its own title; "
        "if it is a draft left by an interrupted upload of this one, delete that draft on "
        "DataSpace and upload again"
    )


def recognise_dataset(
    raw: dict[str, Any], identifier_label: str, identifier_prefix: str
) -> FoundDataset | None:
    """One of our datasets (with the resources we can place), or None if it is not ours."""
    pattern = re.compile(rf"^{re.escape(identifier_prefix)}/(?P<project>{KEBAB})/(?P<key>{KEBAB})$")
    values = [
        m.get("value", "")
        for m in raw.get("metadata") or []
        if (m.get("metadataItem") or {}).get("label") == identifier_label
    ]
    match = next((pattern.match(v) for v in values if pattern.match(v)), None)
    if match is None:
        return None
    key = match["key"]
    items = raw.get("resources") or []
    resources = [r for r in (_resource(key, item) for item in items) if r is not None]
    dictionaries = [d for d in (_dictionary(key, item) for item in items) if d is not None]
    return FoundDataset(
        match["project"],
        key,
        str(raw["id"]),
        raw.get("status") == "PUBLISHED",
        resources,
        dictionaries,
    )


def slot_from_file_name(file_name: str, dataset_key: str) -> tuple[str, str | None] | None:
    """(period, part) from <dataset_key>_<period>[_<part>].<ext>, or None if it does not fit."""
    stem = PurePosixPath(file_name).stem
    if not stem.startswith(f"{dataset_key}_"):
        return None
    period, _, part = stem.removeprefix(f"{dataset_key}_").partition("_")
    try:
        parse_canonical(period)
    except PeriodError:
        return None
    return period, part or None


def _file_name(item: dict[str, Any]) -> str:
    details = item.get("fileDetails") or {}
    return PurePosixPath(str((details.get("file") or {}).get("name") or "")).name


def _resource(key: str, item: dict[str, Any]) -> FoundResource | None:
    details = item.get("fileDetails") or {}
    file_name = _file_name(item)
    slot = slot_from_file_name(file_name, key)
    if slot is None:
        return None
    return FoundResource(
        period=slot[0],
        part=slot[1],
        resource_id=str(item["id"]),
        name=str(item.get("name") or ""),
        file_name=file_name,
        size=int(details.get("size") or 0),
        format=str(details.get("format") or ""),
    )


def _dictionary(key: str, item: dict[str, Any]) -> FoundDictionary | None:
    details = item.get("fileDetails") or {}
    file_name = _file_name(item)
    if not is_dictionary_file(file_name, key):
        return None
    return FoundDictionary(
        file_name, str(item["id"]), str(item.get("name") or ""), int(details.get("size") or 0)
    )
