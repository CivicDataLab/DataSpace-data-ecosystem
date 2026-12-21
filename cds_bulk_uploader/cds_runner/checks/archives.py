"""
Is a ZIP archive (or an XLSX, which is one) safe to hand on?

Read from the archive's index only — nothing is unpacked. Suspicious when:
  - it has more than 10,000 members, or unpacks to more than 1 GB in total;
  - a member over 1 MB unpacks to more than 200 times its packed size (a zip bomb);
  - a member's name is absolute or climbs out with `..` (it would land outside the folder);
  - a member is password-protected.
An archive that cannot be opened at all is corrupt.
"""

import zipfile
from pathlib import Path, PurePosixPath

from cds_runner.checks.thresholds import (
    ARCHIVE_RATIO_MIN_BYTES,
    MAX_ARCHIVE_MEMBERS,
    MAX_ARCHIVE_RATIO,
    MAX_ARCHIVE_UNPACKED_BYTES,
    MB,
)
from cds_runner.checks.verdicts import Failure

ENCRYPTED_FLAG = 0x1


def check_archive(path: Path) -> Failure | None:
    """A Failure when the archive is unsafe or unreadable, else None."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, OSError) as error:
        return Failure(outcome="corrupt", reason=f"the archive cannot be opened: {error}")
    if len(members) > MAX_ARCHIVE_MEMBERS:
        return _suspicious(
            f"the archive has {len(members):,} files (limit {MAX_ARCHIVE_MEMBERS:,})"
        )
    total = sum(member.file_size for member in members)
    if total > MAX_ARCHIVE_UNPACKED_BYTES:
        limit = MAX_ARCHIVE_UNPACKED_BYTES // MB
        return _suspicious(f"the archive unpacks to {total // MB:,} MB (limit {limit:,} MB)")
    for member in members:
        name = PurePosixPath(member.filename.replace("\\", "/"))
        if name.is_absolute() or ".." in name.parts:
            return _suspicious("an archive member would unpack outside its folder")
        if member.flag_bits & ENCRYPTED_FLAG:
            return _suspicious("the archive is password-protected")
        if member.file_size > ARCHIVE_RATIO_MIN_BYTES:
            ratio = member.file_size / max(member.compress_size, 1)
            if ratio > MAX_ARCHIVE_RATIO:
                return _suspicious(f"a member is compressed {ratio:,.0f} times over (a zip bomb)")
    return None


def _suspicious(reason: str) -> Failure:
    return Failure(outcome="suspicious", reason=reason)
