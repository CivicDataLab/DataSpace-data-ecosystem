"""
check_batch — every rule a workbook's metadata must pass, each reported at its cell.

Two levels, as the team decided:

  errors    what DataSpace would refuse or CDL's policy requires: a licence DataSpace offers;
            known sectors (1 to 3), geographies (at least 1) and tags (3 to 8, each 50
            characters or fewer); a valid Source Website; the description DataSpace gets within
            its 1,000 characters; a title within DataSpace's 300; column descriptions within
            1,000; resource names with {period}; the metadata items the uploader fills exist on
            this DataSpace; a title no other dataset in the workbook has (the upload also holds
            back a new dataset whose title the organisation already has on DataSpace);
  warnings  the data team's uploading guidelines (v2, October 2026), which DataSpace-Scrapers
            enforces and which the data team checks when it reviews the drafts: titles of 60
            characters or fewer without a full stop, special characters or (for a dataset that
            keeps updating) a year; summaries of 50 to 400 characters; short method and caveats;
            publisher, smallest unit, frequency and first period filled in; lowercase tags that
            reuse DataSpace's spelling and aren't sector names; every column described, with a
            type, and a key column.

The rules come from DataSpace-Scrapers' cds_runner/metadata_rules.py; the limits are the same.
"""

import re
import string
from urllib.parse import urlparse

from cds_bulk.batch import Batch, ColumnRow, DatasetRow
from cds_bulk.columns import column_text
from cds_bulk.description import render_description
from cds_bulk.policy import Policy
from cds_bulk.problems import Problem, error, warning
from cds_bulk.sheet_schema import (
    FREQUENCIES,
    LANGUAGES,
    NOT_UPDATED,
    SMALLEST_UNITS,
    TIME_STEPS,
)
from cds_runner.metadata_values import check_metadata_value
from cds_runner.reference import Reference, ReferenceMetadataItem, did_you_mean
from cds_toolkit.periods import parse_canonical

MAX_TITLE_CHARS = 60  # the guidelines
MAX_DATASPACE_TITLE_CHARS = 300  # DataSpace's Dataset.title
TITLE_FORBIDDEN = set(':;/\\|_*#@!?"+=<>[]{}&%$^~`')
YEAR_IN_TITLE = re.compile(r"\b(19|20)\d{2}\b")
MIN_SUMMARY_CHARS = 50
MAX_SUMMARY_CHARS = 400
MAX_METHOD_CHARS = 400
MAX_CAVEATS = 5
MAX_CAVEAT_CHARS = 200
MAX_PUBLISHER_CHARS = 200
MAX_DESCRIPTION_CHARS = 1000  # DataSpace's limit for the stored HTML
MAX_TAG_CHARS = 50  # DataSpace's Tag.value
MAX_COLUMN_TEXT_CHARS = 1000  # DataSpace's limit for a column's description
RESOURCE_NAME_PLACEHOLDERS = {"period", "part"}
GRID_PATTERN = re.compile(r"^\d+(\.\d+)? (m|km) grid$")
SOURCE_WEBSITE_LABEL = "Source Website"
DATE_OF_CREATION_LABEL = "Date of Creation of Dataset"
GUIDELINE_DETAILS = ("publisher", "smallest_unit", "frequency", "coverage_start")
WEB_SCHEMES = {"http", "https"}


def check_batch(batch: Batch, reference: Reference, policy: Policy) -> list[Problem]:
    """Every metadata problem in the workbook (the files themselves are checked elsewhere)."""
    problems = _check_metadata_items(batch, reference, policy)
    titles: dict[str, str] = {}
    for dataset in batch.datasets:
        problems += _check_dataset(dataset, reference, policy)
        title = " ".join(dataset.title.casefold().split())
        if title in titles:
            message = f"the same title as {titles[title]}; each dataset needs its own title"
            problems.append(error(dataset.ref("title"), message))
        titles.setdefault(title, dataset.ref("title"))
        problems += _check_columns(dataset, batch.columns_of(dataset.key))
    websites = {dataset.key: dataset.source_website for dataset in batch.datasets}
    for file in batch.files:
        # A blank source_url takes the dataset's Source Website, which is checked above.
        own = file.source_url != websites.get(file.dataset_key)
        if own and urlparse(file.source_url).scheme not in WEB_SCHEMES:
            message = f"'{file.source_url}' is not a web address (start it with https://)"
            problems.append(error(file.ref("source_url"), message))
    return problems


def metadata_item(reference: Reference, label: str) -> ReferenceMetadataItem | None:
    """The one switched-on dataset metadata item with this label, or None."""
    enabled = [item for item in reference.dataset_metadata_items(label) if item.enabled]
    return enabled[0] if len(enabled) == 1 else None


def _check_metadata_items(batch: Batch, reference: Reference, policy: Policy) -> list[Problem]:
    """The items the uploader fills must exist, switched on, on this DataSpace."""
    problems = []
    needed = {policy.source_identifier_label, SOURCE_WEBSITE_LABEL, *policy.required_metadata}
    if any(dataset.date_of_creation for dataset in batch.datasets):
        needed.add(DATE_OF_CREATION_LABEL)
    for label in sorted(needed):
        if metadata_item(reference, label) is None:
            message = (
                f"DataSpace's metadata list has no single switched-on item '{label}'; run "
                "`cds-bulk reference refresh`, or ask the DataSpace team"
            )
            problems.append(error("dataspace/reference.json", message))
    unfilled = set(policy.required_metadata) - {SOURCE_WEBSITE_LABEL}
    for label in sorted(unfilled):
        message = f"policy.yaml requires '{label}', which the workbook has no column for"
        problems.append(error("dataspace/policy.yaml", message))
    return problems


def _check_dataset(dataset: DatasetRow, reference: Reference, policy: Policy) -> list[Problem]:
    problems: list[Problem] = []
    problems += _check_title(dataset)
    problems += _check_text(dataset)
    problems += _check_details(dataset)
    problems += _check_lists(dataset, reference, policy)
    if dataset.license and dataset.license not in reference.licenses:
        hint = _licence_hint(dataset.license, reference)
        message = f"DataSpace has no licence '{dataset.license}'{hint}"
        problems.append(error(dataset.ref("license"), message))
    if dataset.source_website:
        problems += _check_item_value(
            reference, SOURCE_WEBSITE_LABEL, dataset.source_website, dataset.ref("source_website")
        )
    if dataset.date_of_creation:
        problems += _check_item_value(
            reference,
            DATE_OF_CREATION_LABEL,
            dataset.date_of_creation,
            dataset.ref("date_of_creation"),
        )
    problems += _check_resource_name(dataset)
    if dataset.summary and not problems_block_description(problems):
        html = render_description(dataset, reference, policy).html
        if len(html) > MAX_DESCRIPTION_CHARS:
            message = (
                f"the description DataSpace gets is {len(html):,} characters with its "
                f"formatting; DataSpace keeps {MAX_DESCRIPTION_CHARS:,}: shorten the summary, "
                "method or caveats"
            )
            problems.append(error(dataset.ref("summary"), message))
    return problems


def problems_block_description(problems: list[Problem]) -> bool:
    """The description can't be written while a period it names is unreadable."""
    return any("is not a period" in problem.message for problem in problems)


def _check_title(dataset: DatasetRow) -> list[Problem]:
    title, where = dataset.title.strip(), dataset.ref("title")
    problems = []
    if len(title) > MAX_DATASPACE_TITLE_CHARS:
        message = f"{len(title)} characters; DataSpace keeps {MAX_DATASPACE_TITLE_CHARS}"
        problems.append(error(where, message))
    elif len(title) > MAX_TITLE_CHARS:
        message = f"{len(title)} characters; the guidelines ask for {MAX_TITLE_CHARS} or fewer"
        problems.append(warning(where, message))
    if title.endswith("."):
        problems.append(warning(where, "no full stop at the end"))
    found = "".join(sorted({char for char in title if char in TITLE_FORBIDDEN}))
    if found:
        message = f"'{found}' found; use letters, numbers, brackets and the en dash"
        problems.append(warning(where, message))
    if dataset.frequency not in (None, NOT_UPDATED) and YEAR_IN_TITLE.search(title):
        message = "names a year; leave years out of the title of a dataset that keeps updating"
        problems.append(warning(where, message))
    return problems


def _check_text(dataset: DatasetRow) -> list[Problem]:
    problems = []
    chars = len(dataset.summary)
    if dataset.summary and not MIN_SUMMARY_CHARS <= chars <= MAX_SUMMARY_CHARS:
        message = (
            f"{chars} characters; the guidelines ask for {MIN_SUMMARY_CHARS} to {MAX_SUMMARY_CHARS}"
        )
        problems.append(warning(dataset.ref("summary"), message))
    if dataset.method and len(dataset.method) > MAX_METHOD_CHARS:
        message = f"{len(dataset.method)} characters; the guidelines ask for {MAX_METHOD_CHARS}"
        problems.append(warning(dataset.ref("method"), message))
    if len(dataset.caveats) > MAX_CAVEATS:
        message = f"{len(dataset.caveats)} caveats; at most {MAX_CAVEATS}, the ones users most need"
        problems.append(warning(dataset.ref("caveats"), message))
    for number, caveat in enumerate(dataset.caveats, start=1):
        if len(caveat) > MAX_CAVEAT_CHARS:
            message = (
                f"caveat {number} is {len(caveat)} characters; one sentence of "
                f"{MAX_CAVEAT_CHARS} or fewer"
            )
            problems.append(warning(dataset.ref("caveats"), message))
    return problems


def _check_details(dataset: DatasetRow) -> list[Problem]:
    problems = []
    for name in GUIDELINE_DETAILS:
        if getattr(dataset, name) is None:
            message = (
                f"{name} is blank; the guidelines ask for it (it goes in the description's details)"
            )
            problems.append(warning(dataset.ref(name), message))
    if dataset.publisher and len(dataset.publisher) > MAX_PUBLISHER_CHARS:
        message = f"who produced the data, in {MAX_PUBLISHER_CHARS} characters or fewer"
        problems.append(warning(dataset.ref("publisher"), message))
    if (
        dataset.smallest_unit
        and dataset.smallest_unit not in SMALLEST_UNITS
        and not GRID_PATTERN.match(dataset.smallest_unit)
    ):
        message = f"'{dataset.smallest_unit}' is not one of the dropdown's units, or a grid"
        problems.append(warning(dataset.ref("smallest_unit"), message))
    if dataset.frequency and dataset.frequency not in FREQUENCIES:
        message = f"'{dataset.frequency}' is not one of: {', '.join(FREQUENCIES)}"
        problems.append(warning(dataset.ref("frequency"), message))
    if dataset.time_step and dataset.time_step not in TIME_STEPS:
        message = f"'{dataset.time_step}' is not one of: {', '.join(TIME_STEPS)}"
        problems.append(warning(dataset.ref("time_step"), message))
    for language in dataset.languages:
        if language not in LANGUAGES:
            message = f"'{language}' is not English or one of India's 22 scheduled languages"
            problems.append(warning(dataset.ref("languages"), message))
    problems += _check_coverage(dataset)
    return problems


def _check_coverage(dataset: DatasetRow) -> list[Problem]:
    where = dataset.ref("coverage_end")
    if dataset.coverage_end is None:
        if dataset.frequency == NOT_UPDATED:
            return [warning(where, "the last period is needed when frequency is 'not updated'")]
        return []
    if dataset.frequency != NOT_UPDATED:
        message = "only for a dataset that is not updated; otherwise the description goes stale"
        return [warning(where, message)]
    if dataset.coverage_start and parse_canonical(dataset.coverage_end) < parse_canonical(
        dataset.coverage_start
    ):
        return [warning(where, "is before coverage_start")]
    return []


def _check_lists(dataset: DatasetRow, reference: Reference, policy: Policy) -> list[Problem]:
    problems: list[Problem] = []
    sector_names = [sector.name for sector in reference.sectors]
    where = dataset.ref("sectors")
    for name in dataset.sectors:
        if reference.sector(name) is None:
            problems.append(
                error(where, f"unknown sector '{name}'{did_you_mean(name, sector_names)}")
            )
    if len(set(dataset.sectors)) != len(dataset.sectors):
        problems.append(error(where, "a sector is named twice"))
    if dataset.sectors and len(dataset.sectors) < policy.min_sectors:
        problems.append(error(where, f"at least {policy.min_sectors} sectors"))

    names = sorted({geography.name for geography in reference.geographies})
    where = dataset.ref("geographies")
    for name in dataset.geographies:
        matches = reference.geographies_named(name)
        if not matches:
            problems.append(error(where, f"unknown geography '{name}'{did_you_mean(name, names)}"))
        elif len(matches) > 1:
            message = (
                f"'{name}' matches {len(matches)} DataSpace geographies; ask the DataSpace team"
            )
            problems.append(error(where, message))
    if dataset.geographies and len(dataset.geographies) < policy.min_geographies:
        problems.append(error(where, f"at least {policy.min_geographies} geographies"))

    where = dataset.ref("tags")
    if dataset.tags and not policy.min_tags <= len(dataset.tags) <= policy.max_tags:
        message = f"{len(dataset.tags)} tags; {policy.min_tags} to {policy.max_tags} are needed"
        problems.append(error(where, message))
    if len({tag.lower() for tag in dataset.tags}) != len(dataset.tags):
        problems.append(warning(where, "a tag is given twice"))
    sectors_lower = {name.lower() for name in sector_names}
    for tag in dataset.tags:
        if len(tag) > MAX_TAG_CHARS:
            message = f"'{tag}' is {len(tag)} characters; DataSpace keeps {MAX_TAG_CHARS}"
            problems.append(error(where, message))
        if tag != tag.lower():
            problems.append(warning(where, f"'{tag}': tags are lowercase"))
        if tag.lower() in sectors_lower:
            problems.append(warning(where, f"'{tag}' is a sector; tags name narrower topics"))
        same = [known for known in reference.tags if _tag_shape(known) == _tag_shape(tag)]
        if same and tag.lower() not in {known.lower() for known in same}:
            message = f"DataSpace already has the tag '{same[0]}'; use that spelling for '{tag}'"
            problems.append(warning(where, message))
    return problems


def _licence_hint(written: str, reference: Reference) -> str:
    """Licences starting with what was written (CC_BY_4 → CC_BY_4_0_…), else the closest."""
    typed = written.strip().upper().replace("-", "_").replace(" ", "_").replace(".", "_")
    starting = [name for name in reference.licenses if name.startswith(typed)]
    if 0 < len(starting) <= 3:
        return " (did you mean " + " or ".join(f"'{name}'" for name in starting) + "?)"
    return did_you_mean(written, reference.licenses)


def _tag_shape(tag: str) -> str:
    """A tag without case, spaces, hyphens or a plural "s", to find one idea spelt two ways."""
    words = [word for word in re.split(r"[\s_-]+", tag.lower()) if word]
    return " ".join(word[:-1] if len(word) > 3 and word.endswith("s") else word for word in words)


def _check_item_value(reference: Reference, label: str, value: str, where: str) -> list[Problem]:
    item = metadata_item(reference, label)
    if item is None:
        return []  # reported once, by _check_metadata_items
    reason = check_metadata_value(item, value)
    return [error(where, reason)] if reason else []


def _check_resource_name(dataset: DatasetRow) -> list[Problem]:
    template, where = dataset.resource_name, dataset.ref("resource_name")
    if not template:
        return []
    try:
        placeholders = {
            name for _, name, _, _ in string.Formatter().parse(template) if name is not None
        }
    except ValueError as exc:
        return [error(where, f"cannot be filled in: {exc}")]
    problems = []
    if "period" not in placeholders:
        problems.append(error(where, "must contain {period}"))
    for name in sorted(placeholders - RESOURCE_NAME_PLACEHOLDERS):
        problems.append(
            error(where, f"unknown placeholder {{{name}}}; use {{period}} and {{part}}")
        )
    return problems


def _check_columns(dataset: DatasetRow, columns: list[ColumnRow]) -> list[Problem]:
    problems: list[Problem] = []
    for column in columns:
        if not column.description:
            message = (
                "no description yet; say what the column holds, or write 'Not explained by the "
                "source.' (until then DataSpace shows nothing beside it)"
            )
            problems.append(warning(column.ref("description"), message))
        elif len(column_text(column)) > MAX_COLUMN_TEXT_CHARS:
            message = (
                f"{len(column_text(column)):,} characters with its unit; DataSpace keeps "
                f"{MAX_COLUMN_TEXT_CHARS:,}"
            )
            problems.append(error(column.ref("description"), message))
    described = [column for column in columns if column.description]
    if described and not any(column.key for column in described):
        message = f"{dataset.key}: mark the column(s) that together identify a row with key = yes"
        problems.append(warning(described[0].ref("key"), message))
    untyped = [column for column in described if not column.type]
    if untyped:
        message = (
            f"{dataset.key}: {len(untyped)} described column(s) have no type for the data "
            "dictionary"
        )
        problems.append(warning(untyped[0].ref("type"), message))
    return problems
