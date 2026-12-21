"""
What DataSpace already has for one dataset, as the ledger remembers it.

A dataset with no id has not been created yet. `published` is whether DataSpace showed it
publicly when last seen: the uploader leaves new datasets as drafts and a person publishes
them on DataSpace, so it is refreshed from DataSpace before edits that need a draft.
`republish` is set while the uploader has taken a published dataset back to draft to edit
it, so it is published again even if the edit was cut short. `metadata_fingerprint` is the
fingerprint of the DatasetSpec last applied in full; when the wanted spec's fingerprint
differs, the metadata must be sent again. Each resource is remembered by its (period, part)
slot with the fingerprint of the file uploaded into it and of the column descriptions last
written onto its table; each data dictionary by its file name.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ResourceState:
    """One resource on DataSpace. sha256 is empty when unknown (after `cds ledger rebuild`);
    columns_fp is empty until column descriptions have been written onto its table."""

    resource_id: str
    sha256: str
    name: str
    format: str = ""
    size: int = 0
    columns_fp: str = ""

    def holds(self, sha256: str, size: int) -> bool:
        """Whether DataSpace has these bytes (judged by size when the fingerprint is lost)."""
        if self.sha256:
            return self.sha256 == sha256
        return self.size == size


@dataclass(frozen=True)
class DatasetState:
    dataset_id: str | None
    published: bool
    metadata_fingerprint: str | None
    resources: dict[tuple[str, str | None], ResourceState] = field(default_factory=dict)
    republish: bool = False
    dictionaries: dict[str, ResourceState] = field(default_factory=dict)

    @classmethod
    def new(cls) -> "DatasetState":
        """A dataset DataSpace has never seen."""
        return cls(dataset_id=None, published=False, metadata_fingerprint=None)
