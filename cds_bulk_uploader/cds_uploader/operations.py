"""
One planned DataSpace call: which mutation, why, with which variables and (for uploads)
which file.

Ids that only exist once an earlier call has run — the new dataset's id, a new resource's
or data dictionary's id — are written as Ref placeholders and filled in when the call is
sent. In a dry run they print as "<id of dataset cpi-all-india>".

An upload carries either a checked file (`upload`) or a data dictionary (`dictionary`),
whose CSV text is written to a file only while it is being sent.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cds_uploader.documents import DOCUMENTS
from cds_uploader.specs import DictionarySpec, FileSpec


@dataclass(frozen=True)
class Ref:
    """An id from an earlier call: the dataset's, the resource for one (period, part), or a
    data dictionary's (kind "dictionary", its file name in `part`)."""

    kind: str
    dataset_key: str
    period: str | None = None
    part: str | None = None

    def __str__(self) -> str:
        if self.kind == "dataset":
            return f"<id of dataset {self.dataset_key}>"
        if self.kind == "dictionary":
            return f"<id of the {self.part} resource>"
        part = f" {self.part}" if self.part else ""
        return f"<id of the {self.period}{part} resource>"


@dataclass(frozen=True)
class Operation:
    operation: str
    purpose: str
    dataset_key: str
    variables: dict[str, Any]
    upload: FileSpec | None = None
    file_variable: str | None = None
    repeatable: bool = True
    dictionary: DictionarySpec | None = None

    @property
    def document(self) -> str:
        return DOCUMENTS[self.operation]

    @property
    def file(self) -> Path | None:
        return self.upload.path if self.upload else None
