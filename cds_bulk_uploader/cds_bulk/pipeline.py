"""
check_workbook — read a workbook, apply the batch defaults, check the metadata and every file,
and (when nothing blocks) build what the uploader sends.

Every command that reads a workbook goes through here, so `check`, `preview` and `upload`
can never disagree about what is wrong.
"""

from dataclasses import dataclass, field
from pathlib import Path

from cds_bulk.batch import Batch, build_batch
from cds_bulk.file_checks import CheckedFile, check_files
from cds_bulk.policy import Policy
from cds_bulk.problems import Problem, errors
from cds_bulk.rules import check_batch
from cds_bulk.specs import build_specs
from cds_bulk.workbook import read_workbook
from cds_runner.reference import Reference
from cds_uploader.specs import DatasetSpec, FileSpec


@dataclass
class CheckedWorkbook:
    batch: Batch | None
    problems: list[Problem] = field(default_factory=list)
    files: list[CheckedFile] = field(default_factory=list)
    specs: list[DatasetSpec] = field(default_factory=list)
    file_specs: list[FileSpec] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Nothing blocks an upload."""
        return self.batch is not None and not errors(self.problems)


def check_workbook(
    path: Path, reference: Reference, policy: Policy, max_upload_bytes: int
) -> CheckedWorkbook:
    raw, problems = read_workbook(path)
    if raw is None:
        return CheckedWorkbook(None, problems)
    # A cell Excel changed (a date, a number) gets one error, the reader's: what is built from
    # its blank value later ("the period is missing") would only repeat it.
    unreadable = {problem.where for problem in errors(problems)}
    batch, more = build_batch(raw)
    more += check_batch(batch, reference, policy)
    checked, files_problems = check_files(batch, max_upload_bytes)
    more += files_problems
    problems += [problem for problem in more if problem.where not in unreadable]
    result = CheckedWorkbook(batch, _sorted(problems), checked)
    if result.ok:
        result.specs, result.file_specs = build_specs(batch, checked, reference, policy)
    return result


def _sorted(problems: list[Problem]) -> list[Problem]:
    """Errors first, then warnings, each in the order found; no exact repeats."""
    unique = list(dict.fromkeys(problems))
    return [p for p in unique if p.level == "error"] + [p for p in unique if p.level != "error"]
