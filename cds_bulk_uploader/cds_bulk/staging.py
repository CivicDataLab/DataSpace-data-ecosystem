"""
staged — puts a dataset's files where the uploader can send them under their upload names.

DataSpace keeps the name a file is uploaded with, and crash recovery and adoption find a
dataset's resources by that name (<dataset key>_<period>[_<part>].<ext>). Files in a workbook
are called anything, so just before a dataset is sent each file that will be uploaded is
linked (or, across disks, copied) into the run folder under its upload name, and its SHA-256
is read again: a file that changed since `check` is refused rather than sent with the old
fingerprint. The staged files are removed when the dataset is done, sent or not.
"""

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from cds_bulk.file_checks import sha256_of
from cds_uploader.specs import FileSpec


class StagingError(Exception):
    """A file can't be staged, or changed after it was checked."""


@contextmanager
def staged(files: list[FileSpec], folder: Path) -> Iterator[list[FileSpec]]:
    """The same files, each at folder/<upload name>; removed again on the way out."""
    folder.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    out: list[FileSpec] = []
    try:
        for file in files:
            target = folder / file.file_name
            target.unlink(missing_ok=True)
            try:
                os.link(file.path, target)
            except OSError:
                shutil.copyfile(file.path, target)
            made.append(target)
            if sha256_of(target) != file.sha256:
                raise StagingError(
                    f"{file.path} changed after it was checked; run the upload again"
                )
            out.append(replace(file, path=target))
        yield out
    finally:
        for path in made:
            path.unlink(missing_ok=True)
