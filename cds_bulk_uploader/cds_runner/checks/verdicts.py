"""
What the checks decide about each file and about the run as a whole.

Outcomes, from best to worst:
  - succeeded      the file may go to DataSpace;
  - website_error  the site gave us nothing usable (empty file, error page, no data rows);
  - corrupt        the file is broken or mislabelled (wrong format, bad period, unknown key);
  - suspicious     the file looks hostile (zip bomb, path tricks, outside the run folder).

The run's outcome is its worst file's. Files that succeeded are uploaded even when another
file failed — except after a suspicious file, when nothing from the run is uploaded.
"""

from typing import Literal

from pydantic import BaseModel

Outcome = Literal["succeeded", "website_error", "corrupt", "suspicious"]
SEVERITY: dict[str, int] = {"succeeded": 0, "website_error": 1, "corrupt": 2, "suspicious": 3}


class Failure(BaseModel):
    """One failed check: how bad, and why in plain words."""

    outcome: Outcome
    reason: str


class FileVerdict(BaseModel):
    """The checks' verdict on one file the scraper returned."""

    dataset: str
    period: str
    part: str | None
    file_name: str
    source_url: str
    outcome: Outcome
    reason: str = ""
    size: int = 0
    sha256: str = ""
    format: str = ""

    @property
    def identity(self) -> tuple[str, str, str | None]:
        return (self.dataset, self.period, self.part)


class RunVerdict(BaseModel):
    """The checks' verdict on a whole run."""

    outcome: Outcome
    message: str = ""
    files: list[FileVerdict] = []

    def uploadable(self) -> list[FileVerdict]:
        """Files that may go to DataSpace: none after a suspicious file, else those that passed."""
        if self.outcome == "suspicious":
            return []
        return [verdict for verdict in self.files if verdict.outcome == "succeeded"]


def worst(outcomes: list[Outcome]) -> Outcome:
    return max(outcomes, key=lambda outcome: SEVERITY[outcome], default="succeeded")
