"""
A problem found in a workbook or one of its files: where, how bad, and what to do.

Errors stop `cds-bulk upload` (DataSpace would refuse the dataset, or CDL's policy requires
the value). Warnings are the data team's uploading guidelines and other things worth fixing
before the drafts are reviewed; they never stop an upload.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Level = Literal["error", "warning"]


@dataclass(frozen=True)
class Problem:
    level: Level
    where: str  # a cell such as "datasets!C5", a sheet, or a file path
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}"


def error(where: str, message: str) -> Problem:
    return Problem("error", where, message)


def warning(where: str, message: str) -> Problem:
    return Problem("warning", where, message)


def errors(problems: Iterable[Problem]) -> list[Problem]:
    return [problem for problem in problems if problem.level == "error"]


def warnings(problems: Iterable[Problem]) -> list[Problem]:
    return [problem for problem in problems if problem.level == "warning"]
