"""
Is the file what its name says, in a format DataSpace accepts?

DataSpace decides a file's format twice — from its extension and from its bytes with
libmagic — and refuses the file when the two disagree. check_content_matches_extension()
applies the same test with the same mapping (copied from DataSpaceBackend's
api/utils/constants.py FORMAT_MAPPING), so a file DataSpace would refuse fails here first.

An HTML page saved under a data file's name — the usual shape of an error or login page —
is caught before that, and reported as a website error rather than a corrupt file.
"""

from pathlib import Path

import magic

from cds_runner.checks.thresholds import DATASPACE_FORMATS, HTML_SNIFF_BYTES
from cds_runner.checks.verdicts import Failure

MIME_FORMATS = {
    "text/csv": "CSV",
    "application/csv": "CSV",
    "text/plain": "CSV",
    "application/json": "JSON",
    "application/geo+json": "JSON",
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "XLSX",
    "application/vnd.ms-excel": "XLS",
    "application/xml": "XML",
    "text/xml": "XML",
    "application/gml+xml": "XML",
    "application/xhtml+xml": "XML",
    "application/zip": "ZIP",
}
HTML_STARTS = (b"<!doctype html", b"<html")


def extension_of(path: Path) -> str:
    return path.suffix.lower().removeprefix(".")


def check_extension(path: Path) -> Failure | None:
    """The extension must be one DataSpace accepts."""
    extension = extension_of(path)
    if extension not in DATASPACE_FORMATS:
        accepted = ", ".join(sorted(DATASPACE_FORMATS))
        return Failure(
            outcome="corrupt",
            reason=f"DataSpace does not accept .{extension} files ({accepted}); convert it first",
        )
    return None


def check_not_html_page(path: Path) -> Failure | None:
    """An HTML page under a data file's name is an error or login page from the site."""
    with path.open("rb") as handle:
        head = handle.read(HTML_SNIFF_BYTES).lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(HTML_STARTS) or magic.from_file(str(path), mime=True) == "text/html":
        return Failure(
            outcome="website_error",
            reason="the file is an HTML page, probably an error or login page from the site",
        )
    return None


def check_content_matches_extension(path: Path) -> Failure | None:
    """libmagic's reading of the bytes must give the same DataSpace format as the extension."""
    expected = DATASPACE_FORMATS[extension_of(path)]
    mime = magic.from_file(str(path), mime=True)
    found = MIME_FORMATS.get(mime)
    if found != expected:
        return Failure(
            outcome="corrupt",
            reason=f"the content is {found or mime} but the name says .{extension_of(path)}",
        )
    return None
