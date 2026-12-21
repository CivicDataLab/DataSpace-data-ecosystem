"""
What DataSpace already has for a scraper (ctx.known), so a re-run can skip unchanged periods.

The worker writes known.json into the run folder before the scrape, from the ledger: for
each dataset, the periods (and parts) already uploaded with their file fingerprints (None when
the server doesn't know it: after a ledger rebuild, or for a file another machine uploaded). A
scraper that skips known periods must still return at least one file — re-downloading the
latest period, which sources revise most often, is the usual choice — because a run that
returns nothing counts as a failure.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from cds_toolkit.periods import Period


@dataclass(frozen=True)
class KnownFile:
    period: str
    part: str | None
    sha256: str | None
    size: int


class KnownFiles:
    """One dataset's files already on DataSpace."""

    def __init__(self, files: list[KnownFile]) -> None:
        self._by_key = {(f.period, f.part): f for f in files}

    def has(self, period: Period | str, part: str | None = None) -> bool:
        return (str(period), part) in self._by_key

    def fingerprint(self, period: Period | str, part: str | None = None) -> str | None:
        """The SHA-256 of the file DataSpace has for this period, or None (unknown, or none)."""
        known = self._by_key.get((str(period), part))
        return known.sha256 if known else None

    def periods(self) -> list[str]:
        return sorted({period for period, _ in self._by_key})


def read_known_files(path: Path) -> dict[str, list[KnownFile]]:
    """known.json as {dataset: [KnownFile]}; empty when the file is absent (a local run)."""
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {dataset: [KnownFile(**item) for item in items] for dataset, items in raw.items()}


def write_known_files(path: Path, known: dict[str, list[KnownFile]]) -> None:
    data = {dataset: [asdict(item) for item in items] for dataset, items in sorted(known.items())}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
