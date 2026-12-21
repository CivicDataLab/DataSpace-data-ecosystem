"""
The DataSpace reference snapshot (dataspace/reference.json) and lookups by human name.

DataSpace refers to sectors, geographies and metadata items only by internal id, and its
metadata items exist only in the live database. The snapshot is a copy of them, refreshed
by `cds reference refresh`. Engineers write names in metadata.yaml; the validator checks
them here and the uploader turns them into ids. The snapshot also lists the tags datasets
already use, so a new dataset reuses a tag instead of spelling the same idea another way,
and the licences DataSpace offers, so a dataset names one DataSpace will accept. A snapshot
without its licences is refused rather than read as "DataSpace offers none".

`source` is "live" for a snapshot read from DataSpace (its public lists; nothing signs in)
and "example" for the placeholder committed before the first refresh — the uploader refuses
live mode on the example.
"""

import difflib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

MetadataDataType = Literal["STRING", "NUMBER", "SELECT", "MULTISELECT", "DATE", "URL"]


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReferenceSector(_Row):
    id: str
    name: str
    slug: str


class ReferenceGeography(_Row):
    id: int
    name: str
    type: str
    parent: str | None


class ReferenceMetadataItem(_Row):
    id: str
    label: str
    data_type: MetadataDataType
    options: list[str]
    validators: list[str]
    validator_options: Any
    type: str
    model: str
    enabled: bool


class Reference(_Row):
    """The whole snapshot, with lookups that return None when a name is unknown."""

    source: Literal["live", "example"]
    note: str | None = None
    dataspace_url: str | None
    sectors: list[ReferenceSector]
    geographies: list[ReferenceGeography]
    metadata_items: list[ReferenceMetadataItem]
    licenses: list[str]
    tags: list[str] = []

    def sector(self, name: str) -> ReferenceSector | None:
        return next((sector for sector in self.sectors if sector.name == name), None)

    def geographies_named(self, name: str) -> list[ReferenceGeography]:
        return [geo for geo in self.geographies if geo.name == name]

    def indian_states(self) -> set[str]:
        """Names of India's states and union territories (DataSpace types both as STATE)."""
        return {g.name for g in self.geographies if g.type == "STATE" and g.parent == "India"}

    def dataset_metadata_items(self, label: str) -> list[ReferenceMetadataItem]:
        """Metadata items for datasets (not resources or use cases) with this label."""
        return [i for i in self.metadata_items if i.label == label and i.model == "DATASET"]

    def dataset_metadata_labels(self) -> list[str]:
        return sorted({item.label for item in self.metadata_items if item.model == "DATASET"})


def load_reference(path: Path) -> Reference:
    """Reads and checks dataspace/reference.json."""
    return Reference.model_validate(json.loads(path.read_text(encoding="utf-8")))


def write_reference(reference: Reference, path: Path) -> None:
    """Writes the snapshot with stable ordering, so it only changes when DataSpace does."""
    text = json.dumps(reference.model_dump(mode="json"), indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def closest_name(name: str, names: list[str]) -> str | None:
    """The known name nearest to a misspelt one, ignoring case; None if nothing is close."""
    by_lower = {known.lower(): known for known in names}
    matches = difflib.get_close_matches(name.lower(), list(by_lower), n=1, cutoff=0.6)
    return by_lower[matches[0]] if matches else None


def did_you_mean(name: str, names: list[str]) -> str:
    """' (did you mean 'X'?)' when a close name exists, else an empty string."""
    suggestion = closest_name(name, names)
    return f" (did you mean '{suggestion}'?)" if suggestion else ""
