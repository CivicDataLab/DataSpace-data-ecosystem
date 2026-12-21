"""
build_dictionaries — a dataset's data dictionaries, written from its `columns:` in the data
team's format (the guidelines' part 3): a UTF-8 CSV with one row per column — column_name,
description, data_type, unit, allowed_values, is_key, notes — uploaded as a resource of its
own beside the data files.

One dictionary per dataset, unless the source added or dropped columns over time (`from` /
`until` on a column): then one per stretch of periods whose files share the same columns,
named for its stretch ("Data dictionary, from 2024-25"; "Data dictionary, up to 2023-24").
The stretches come from metadata.yaml alone, so the same metadata always gives the same
dictionaries, byte for byte, and a dictionary is only sent again when its text changes.

File names are <dataset_key>_dictionary[-<stretch>].csv. They never read as a period, so
nothing mistakes a dictionary for one period's file, and `cds ledger rebuild` can tell them
apart by name.
"""

import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from typing import Protocol

from cds_toolkit.periods import parse_canonical
from cds_uploader.specs import DictionarySpec

DICTIONARY_NAME = "Data dictionary"
DICTIONARY_SUFFIX = "_dictionary"
HEADER = ("column_name", "description", "data_type", "unit", "allowed_values", "is_key", "notes")
# What DataSpace shows beside each column of a dictionary itself.
DICTIONARY_COLUMN_TEXTS = {
    "column_name": "The column's name exactly as it appears in the data files.",
    "description": "What the column holds, in one sentence.",
    "data_type": "text, integer, decimal, date, timestamp, boolean or geometry.",
    "unit": "The unit of measurement, or blank.",
    "allowed_values": "A range such as 0–100, or the allowed labels separated by semicolons.",
    "is_key": "true when the column is part of the key that identifies a row.",
    "notes": "Anything else a user needs to know about the column.",
}


class ColumnConfig(Protocol):
    """One described column. In DataSpace-Scrapers this is cds_runner.models.ColumnConfig;
    the bulk tool passes its own column rows, which have the same attributes."""

    @property
    def name(self) -> str: ...
    @property
    def description(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def unit(self) -> str | None: ...
    @property
    def allowed_values(self) -> str | None: ...
    @property
    def key(self) -> bool: ...
    @property
    def notes(self) -> str | None: ...
    @property
    def first_period(self) -> str | None: ...
    @property
    def last_period(self) -> str | None: ...


@dataclass(frozen=True)
class _Cut:
    """Where one stretch of periods ends and the next begins."""

    day: date
    starts: str  # how the stretch after the cut is named: "from 2024-25", "after 2023-24"
    ends: str  # how the stretch before it is named: "before 2024-25", "up to 2023-24"


def build_dictionaries(dataset_key: str, columns: list[ColumnConfig]) -> list[DictionarySpec]:
    """The dataset's data dictionaries; none when it describes no columns."""
    if not columns:
        return []
    cuts = _cuts(columns)
    bounds = [None, *cuts, None]
    groups: list[tuple[_Cut | None, _Cut | None, list[ColumnConfig]]] = []
    for lower, upper in pairwise(bounds):
        inside = [column for column in columns if _covers(column, lower, upper)]
        if groups and [c.name for c in groups[-1][2]] == [c.name for c in inside]:
            groups[-1] = (groups[-1][0], upper, inside)
        else:
            groups.append((lower, upper, inside))
    groups = [group for group in groups if group[2]]
    if len(groups) == 1:
        return [_dictionary(f"{dataset_key}{DICTIONARY_SUFFIX}.csv", DICTIONARY_NAME, groups[0][2])]
    return [
        _dictionary(
            f"{dataset_key}{DICTIONARY_SUFFIX}-{_slug(lower, upper)}.csv",
            f"{DICTIONARY_NAME}, {_words(lower, upper)}",
            inside,
        )
        for lower, upper, inside in groups
    ]


def is_dictionary_file(file_name: str, dataset_key: str) -> bool:
    """Whether a file name on DataSpace is one of this dataset's dictionaries."""
    stem, dot, extension = file_name.rpartition(".")
    prefix = f"{dataset_key}{DICTIONARY_SUFFIX}"
    return dot == "." and extension == "csv" and (stem == prefix or stem.startswith(f"{prefix}-"))


def _cuts(columns: list[ColumnConfig]) -> list[_Cut]:
    cuts: dict[date, _Cut] = {}
    for column in columns:
        if column.last_period:
            period = parse_canonical(column.last_period)
            day = period.end + timedelta(days=1)
            cuts.setdefault(day, _Cut(day, f"after {period.label}", f"up to {period.label}"))
    for column in columns:
        if column.first_period:
            period = parse_canonical(column.first_period)
            # A column that starts where another stops: name the stretch by the new column.
            cuts[period.start] = _Cut(
                period.start, f"from {period.label}", f"before {period.label}"
            )
    return [cuts[day] for day in sorted(cuts)]


def _covers(column: ColumnConfig, lower: _Cut | None, upper: _Cut | None) -> bool:
    if column.first_period and (
        lower is None or lower.day < parse_canonical(column.first_period).start
    ):
        return False
    return not (
        column.last_period
        and (upper is None or upper.day > parse_canonical(column.last_period).end + timedelta(1))
    )


def _words(lower: _Cut | None, upper: _Cut | None) -> str:
    return " ".join(words for words in (lower and lower.starts, upper and upper.ends) if words)


def _slug(lower: _Cut | None, upper: _Cut | None) -> str:
    return "-".join(_words(lower, upper).lower().replace("up to", "until").split())


def _dictionary(file_name: str, display_name: str, columns: list[ColumnConfig]) -> DictionarySpec:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    for column in columns:
        writer.writerow(
            [
                column.name,
                column.description.strip(),
                column.type,
                column.unit or "",
                column.allowed_values or "",
                "true" if column.key else "false",
                column.notes or "",
            ]
        )
    return DictionarySpec(file_name, display_name, out.getvalue(), dict(DICTIONARY_COLUMN_TEXTS))
