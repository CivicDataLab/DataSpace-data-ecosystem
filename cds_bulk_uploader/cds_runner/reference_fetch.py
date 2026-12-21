"""
Reads DataSpace's lists into a reference snapshot, and describes what changed.

One GraphQL query reads the metadata items, sectors, geographies, the tags datasets use and
the licences DataSpace offers — lists DataSpace shows anyone, so nothing signs in and no
secret is needed. The answer is checked with pydantic (it comes from outside) and sorted, so
the snapshot file only changes when DataSpace does. Tag changes are counted, not listed:
every upload can add some.
Organisations are not read: every dataset goes to the one in policy.yaml, and whether the
uploading account belongs to it is checked when it signs in.

DataSpace has no query for its licences: they are the values of its `DatasetLicense` enum,
read by asking the schema about that type. If DataSpace renames the type, or answers with no
licences, the read fails and the committed snapshot stays as it was.

DataSpace serves its metadata items as `metadata`. The `metadataList` in its metadata schema
file is never registered, so asking for it fails.

DataSpace names its metadata validators as enum values (REGEX, MIN_LENGTH, RANGE); the
snapshot stores the names DataSpace's own code uses (regex_validator, …).
"""

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from cds_runner.reference import (
    Reference,
    ReferenceGeography,
    ReferenceMetadataItem,
    ReferenceSector,
)

REFERENCE_QUERY = """
query ReferenceSnapshot {
  metadata { id label dataType options validator validatorOptions type model enabled }
  sectors { id name slug }
  geographies { id name type parentId { name } }
  tags { value }
  licenses: __type(name: "DatasetLicense") { enumValues { name } }
}
"""
VALIDATOR_NAMES = {
    "REGEX": "regex_validator",
    "MIN_LENGTH": "min_length_validator",
    "RANGE": "range_validator",
}


class GraphQLCaller(Protocol):
    def call(self, document: str, variables: dict[str, Any]) -> dict[str, Any]: ...


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class _MetadataItem(_Answer):
    id: str
    label: str
    data_type: str = Field(alias="dataType")
    options: list[str] | None
    validator: list[str]
    validator_options: Any = Field(alias="validatorOptions")
    type: str
    model: str
    enabled: bool


class _Sector(_Answer):
    id: str
    name: str
    slug: str


class _Parent(_Answer):
    name: str


class _Geography(_Answer):
    id: int
    name: str
    type: str
    parent: _Parent | None = Field(alias="parentId")


class _Tag(_Answer):
    value: str


class _EnumValue(_Answer):
    name: str


class _LicenceType(_Answer):
    enum_values: list[_EnumValue] = Field(alias="enumValues", min_length=1)


class _Snapshot(_Answer):
    metadata: list[_MetadataItem]
    sectors: list[_Sector]
    geographies: list[_Geography]
    tags: list[_Tag]
    licenses: _LicenceType


def read_reference(client: GraphQLCaller, dataspace_url: str) -> Reference:
    """Reads DataSpace's lists into a "live" Reference."""
    answer = _Snapshot.model_validate(client.call(REFERENCE_QUERY, {}))
    return Reference(
        source="live",
        dataspace_url=dataspace_url,
        sectors=sorted(
            (ReferenceSector(id=s.id, name=s.name, slug=s.slug) for s in answer.sectors),
            key=lambda sector: sector.name,
        ),
        geographies=sorted(
            (
                ReferenceGeography(
                    id=g.id, name=g.name, type=g.type, parent=g.parent.name if g.parent else None
                )
                for g in answer.geographies
            ),
            key=lambda geography: geography.id,
        ),
        metadata_items=sorted(
            (_metadata_item(item) for item in answer.metadata), key=lambda item: int(item.id)
        ),
        licenses=sorted({value.name for value in answer.licenses.enum_values}),
        tags=sorted({tag.value for tag in answer.tags}),
    )


def describe_reference_changes(old: Reference, new: Reference) -> list[str]:
    """Plain-English lines for a pull request: what was added, removed or changed."""
    if old.source != new.source:
        return [f"replaced the example snapshot with one read from {new.dataspace_url}"]
    lines: list[str] = []
    lines += _compare("sector", {s.name: s for s in old.sectors}, {s.name: s for s in new.sectors})
    lines += _compare(
        "metadata item",
        {m.label: m for m in old.metadata_items},
        {m.label: m for m in new.metadata_items},
    )
    lines += _compare(
        "geography", {g.name: g for g in old.geographies}, {g.name: g for g in new.geographies}
    )
    lines += [f"added licence '{name}'" for name in sorted(set(new.licenses) - set(old.licenses))]
    lines += [f"removed licence '{name}'" for name in sorted(set(old.licenses) - set(new.licenses))]
    added, removed = set(new.tags) - set(old.tags), set(old.tags) - set(new.tags)
    if added or removed:
        lines.append(f"tags: {len(added)} added, {len(removed)} removed")
    return lines


def _compare(kind: str, old: dict[str, BaseModel], new: dict[str, BaseModel]) -> list[str]:
    lines = [f"added {kind} '{name}'" for name in sorted(new.keys() - old.keys())]
    lines += [f"removed {kind} '{name}'" for name in sorted(old.keys() - new.keys())]
    lines += [
        f"changed {kind} '{name}'"
        for name in sorted(old.keys() & new.keys())
        if old[name] != new[name]
    ]
    return lines


def _metadata_item(item: _MetadataItem) -> ReferenceMetadataItem:
    return ReferenceMetadataItem(
        id=item.id,
        label=item.label,
        data_type=item.data_type,  # pydantic checks it is a known type
        options=item.options or [],
        validators=[VALIDATOR_NAMES.get(name, name.lower()) for name in item.validator],
        validator_options=item.validator_options,
        type=item.type,
        model=item.model,
        enabled=item.enabled,
    )
