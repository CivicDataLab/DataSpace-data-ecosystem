"""
What the uploader is told: how each dataset should look on DataSpace (DatasetSpec) and
which checked files belong to it (FileSpec).

The runner builds these from metadata.yaml, the reference snapshot and the file checks, so
the uploader deals only in DataSpace ids and values — never in YAML or human names, except
the names it keeps for the preview.

A dataset also carries what DataSpace shows beside each column of its tables (ColumnSpec,
for the periods whose files have the column) and its data dictionaries (DictionarySpec: a
small CSV the runner writes from metadata.yaml, uploaded as a resource of its own).
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from cds_toolkit.periods import parse_canonical


@dataclass(frozen=True)
class NamedId[T: (str, int)]:
    """A sector or geography: its name for people, its id for DataSpace."""

    name: str
    id: T


@dataclass(frozen=True)
class MetadataEntry:
    """One DataSpace metadata item and the value to store in it."""

    label: str
    id: str
    value: str


# Fields not sent with the dataset itself: the preview's text, and what goes onto resources
# (column descriptions, dictionaries), which never needs the dataset taken back to draft.
NOT_SENT = ("description_preview", "columns", "dictionaries")


@dataclass(frozen=True)
class ColumnSpec:
    """What DataSpace shows beside one column, and the dates of the files that have it."""

    name: str
    text: str
    first_day: date | None = None
    last_day: date | None = None

    def in_period(self, period: str) -> bool:
        """Whether a file of this canonical period has the column."""
        span = parse_canonical(period)
        if self.first_day and span.start < self.first_day:
            return False
        return not (self.last_day and span.end > self.last_day)


@dataclass(frozen=True)
class DictionarySpec:
    """One data dictionary: its file name on DataSpace, its resource name and its CSV text."""

    file_name: str
    display_name: str
    content: str
    columns: dict[str, str] = field(default_factory=dict)

    @property
    def data(self) -> bytes:
        return self.content.encode("utf-8")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def size(self) -> int:
        return len(self.data)


def columns_fingerprint(columns: dict[str, str]) -> str:
    """Changes whenever the column descriptions to send change."""
    canonical = json.dumps(columns, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class DatasetSpec:
    """One dataset exactly as DataSpace should show it. `description` is the HTML DataSpace
    stores; `description_preview` is the same text as markdown, for the preview."""

    scraper_id: str
    key: str
    organization: str
    title: str
    description: str
    tags: list[str]
    license: str
    access_type: str
    sectors: list[NamedId[str]]
    geographies: list[NamedId[int]]
    metadata: list[MetadataEntry]
    resource_name: str
    description_preview: str = ""
    columns: list[ColumnSpec] = field(default_factory=list)
    dictionaries: list[DictionarySpec] = field(default_factory=list)

    def fingerprint(self) -> str:
        """Changes whenever anything the uploader sends about the dataset changes."""
        sent = {name: value for name, value in asdict(self).items() if name not in NOT_SENT}
        canonical = json.dumps(sent, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def resource_display_name(self, period_label: str, part: str | None) -> str:
        """The resource name for one period (and part), from resource_name."""
        return self.resource_name.format(period=period_label, part=part or "")

    def column_texts(self, period: str) -> dict[str, str]:
        """Column name → what DataSpace shows beside it, for a file of this period."""
        return {column.name: column.text for column in self.columns if column.in_period(period)}


@dataclass(frozen=True)
class FileSpec:
    """One checked file, ready to upload as a resource."""

    dataset_key: str
    period: str
    period_label: str
    part: str | None
    path: Path
    file_name: str
    sha256: str
    size: int
    format: str
    source_url: str

    @property
    def slot(self) -> tuple[str, str | None]:
        """(period, part) — one resource on DataSpace per slot."""
        return (self.period, self.part)
