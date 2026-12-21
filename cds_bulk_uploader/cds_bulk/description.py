"""
render_description — the description DataSpace shows for a dataset, written from the workbook's
columns, as paragraphs of sentences and never as a list (the user's decision, 2026-12-21):

  1. the summary: what the data contains and why it was compiled;
  2. the details: the places covered and the smallest unit; the period and how often it is
     updated; the time step; who produced the data, linked to the source page; and the
     languages and contact when there are any;
  3. "How it was made:", when the data was changed beyond its file format;
  4. "Before you use it:", the caveats, one sentence each, when there are any.

Follows DataSpace-Scrapers' cds_runner/description.py, reading a workbook row instead of
metadata.yaml, with the same content; the source puts the details and caveats in lists.
DataSpace stores descriptions as HTML and puts them into its pages without cleaning them, so
every piece of text is escaped and only <p>, <strong> and <a href> are written; a link is made
only to a web address. DataSpace keeps at most 1,000 characters, tags included; the rules check
the length.

The same content comes back as markdown for the preview.
"""

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from cds_bulk.batch import DatasetRow
from cds_bulk.policy import Policy
from cds_bulk.sheet_schema import NOT_UPDATED
from cds_runner.reference import Reference
from cds_toolkit.periods import parse_canonical

LINKABLE_SCHEMES = {"http", "https"}
# More places than this are counted ("12 states and union territories") instead of named.
MAX_NAMED_PLACES = 4
UPDATED = {
    "daily": "every day",
    "weekly": "every week",
    "monthly": "every month",
    "quarterly": "every quarter",
    "annual": "every year",
    "irregular": "irregularly",
}
MARKDOWN_SPECIALS = re.compile(r"([\\`*_\[\]<>|#])")


@dataclass(frozen=True)
class Description:
    """One description, as DataSpace stores it (HTML) and as the preview shows it (markdown)."""

    html: str
    markdown: str


@dataclass(frozen=True)
class _Link:
    text: str
    url: str


type _Line = tuple[str | _Link, ...]


@dataclass(frozen=True)
class _Paragraph:
    line: _Line
    lead: str | None = None  # a bold lead-in: "Before you use it:"


def render_description(dataset: DatasetRow, reference: Reference, policy: Policy) -> Description:
    """The description DataSpace should show for one dataset."""
    paragraphs = [_Paragraph((dataset.summary,))]
    details = _details(dataset, reference, policy)
    if details:
        paragraphs.append(_Paragraph(_sentences(details)))
    if dataset.method:
        paragraphs.append(_Paragraph(_sentences([(dataset.method,)]), "How it was made"))
    if dataset.caveats:
        caveats = _sentences([(caveat,) for caveat in dataset.caveats])
        paragraphs.append(_Paragraph(caveats, "Before you use it"))
    return Description(html=_html(paragraphs), markdown=_markdown(paragraphs))


def _sentences(lines: Sequence[_Line]) -> _Line:
    """The lines as one run of sentences, each ending with a full stop."""
    out: list[str | _Link] = []
    for line in lines:
        if not line:
            continue
        if out:
            out.append(" ")
        out += line
        last = line[-1].text if isinstance(line[-1], _Link) else line[-1]
        if not last.rstrip().endswith((".", "?", "!")):
            out.append(".")
    return tuple(out)


def _details(dataset: DatasetRow, reference: Reference, policy: Policy) -> tuple[_Line, ...]:
    lines: list[_Line] = []
    coverage = _coverage(dataset, reference)
    if coverage:
        lines.append((f"Coverage: {coverage}",))
    period = _period(dataset)
    if period:
        lines.append((f"Period: {period}",))
    if dataset.time_step:
        lines.append((f"Time step: {dataset.time_step}",))
    if dataset.publisher:
        lines.append(("Source: ", _source(dataset.publisher, dataset.source_website)))
    if dataset.languages:
        label = "Languages" if len(dataset.languages) > 1 else "Language"
        lines.append((f"{label}: {_and(dataset.languages)}",))
    if policy.contact_email:
        lines.append(("Contact: ", _Link(policy.contact_email, f"mailto:{policy.contact_email}")))
    return tuple(lines)


def _coverage(dataset: DatasetRow, reference: Reference) -> str:
    parts = []
    if dataset.geographies:
        parts.append(_places(dataset.geographies, reference))
    if dataset.smallest_unit:
        parts.append(f"smallest unit: {dataset.smallest_unit}")
    if dataset.districts:
        parts.append(f"districts: {', '.join(dataset.districts)}")
    return "; ".join(parts)


def _places(geographies: list[str], reference: Reference) -> str:
    all_states = reference.indian_states()
    states = [name for name in geographies if name in all_states]
    if len(states) <= MAX_NAMED_PLACES:
        return _and(geographies)
    others = [name for name in geographies if name not in all_states]
    if set(states) == all_states:
        counted = "every state and union territory"
    else:
        counted = f"{len(states)} states and union territories"
    return _and([*others, counted])


def _period(dataset: DatasetRow) -> str:
    if not dataset.coverage_start:
        return ""
    start = parse_canonical(dataset.coverage_start).label
    if dataset.frequency == NOT_UPDATED:
        end = parse_canonical(dataset.coverage_end).label if dataset.coverage_end else start
        span = start if end == start else f"{start} to {end}"
        return f"{span}, not updated"
    if dataset.frequency in UPDATED:
        return f"from {start}, updated {UPDATED[dataset.frequency]}"
    return f"from {start}"


def _source(publisher: str, url: str) -> str | _Link:
    if urlparse(url).scheme in LINKABLE_SCHEMES:
        return _Link(publisher, url)
    return publisher


def _and(names: Sequence[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _html(paragraphs: list[_Paragraph]) -> str:
    out: list[str] = []
    for paragraph in paragraphs:
        lead = f"<strong>{html.escape(paragraph.lead)}:</strong> " if paragraph.lead else ""
        out.append(f"<p>{lead}{_html_line(paragraph.line)}</p>")
    return "\n".join(out)


def _html_line(line: _Line) -> str:
    return "".join(
        f'<a href="{html.escape(piece.url)}">{html.escape(piece.text)}</a>'
        if isinstance(piece, _Link)
        else html.escape(piece)
        for piece in line
    )


def _markdown(paragraphs: list[_Paragraph]) -> str:
    out: list[str] = []
    for paragraph in paragraphs:
        lead = f"**{_md(paragraph.lead)}:** " if paragraph.lead else ""
        out.append(lead + _md_line(paragraph.line))
    return "\n\n".join(out)


def _md_line(line: _Line) -> str:
    return "".join(
        f"[{_md(piece.text)}](<{_md_url(piece.url)}>)" if isinstance(piece, _Link) else _md(piece)
        for piece in line
    )


def _md_url(url: str) -> str:
    return url.replace("<", "%3C").replace(">", "%3E")


def _md(text: str) -> str:
    return MARKDOWN_SPECIALS.sub(r"\\\1", text)
