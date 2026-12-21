"""
The DataSpace preview: what a scraper will put on DataSpace, as markdown for a pull-request
comment or a run report.

For each dataset: its title and description (as markdown, with its paragraphs and lists), a
table of every field DataSpace will show (licence, access, sectors, geographies, tags, each
metadata item), what DataSpace will show beside each column (collapsed), then one line per
file and data dictionary with its resource name, period, format, size and what happens to
it, and finally the calls that will be sent — with a note when a new dataset will be left
as a draft for a person to check and publish on DataSpace. Reviewers compare it with the
source page before approving.
It is built from the same plans the uploader sends, so it cannot drift from what DataSpace
receives.
"""

from collections import Counter

from cds_uploader.mapper import DatasetPlan
from cds_uploader.specs import DatasetSpec, FileSpec

LICENCE_NAMES = {
    "GOVERNMENT_OPEN_DATA_LICENSE": "Government Open Data Licence – India",
    "CC_BY_4_0_ATTRIBUTION": "CC BY 4.0",
    "CC_BY_SA_4_0_ATTRIBUTION_SHARE_ALIKE": "CC BY-SA 4.0",
    "OPEN_DATA_COMMONS_BY_ATTRIBUTION": "Open Data Commons Attribution",
    "OPEN_DATABASE_LICENSE": "Open Database Licence (ODbL)",
}
KB = 1024
DRAFT_NOTE = "_Left as a draft on DataSpace: a person checks it there and publishes it._"


def render_preview(
    scraper_id: str,
    organization: str,
    datasets: list[tuple[DatasetSpec, DatasetPlan]],
    *,
    note: str | None = None,
    upload_limit_mb: int = 50,
) -> str:
    """The whole preview for one scraper."""
    files = sum(len(plan.new) + len(plan.replaced) for _, plan in datasets)
    lines = [
        f"### DataSpace preview: `{scraper_id}`",
        "",
        f"**Organisation:** {organization} · {len(datasets)} dataset(s), {files} file(s) to upload",
    ]
    if note:
        lines += ["", f"_{note}_"]
    for spec, plan in datasets:
        lines += ["", *_dataset_section(spec, plan, upload_limit_mb)]
    return "\n".join(lines) + "\n"


def _dataset_section(spec: DatasetSpec, plan: DatasetPlan, upload_limit_mb: int) -> list[str]:
    fields = [
        ("Licence", LICENCE_NAMES.get(spec.license, spec.license)),
        ("Access", spec.access_type.title()),
        ("Sectors", ", ".join(sector.name for sector in spec.sectors)),
        ("Geographies", ", ".join(geography.name for geography in spec.geographies)),
        ("Tags", ", ".join(spec.tags)),
        *[(entry.label, entry.value) for entry in spec.metadata],
    ]
    lines = [
        f"#### {_cell(spec.title)}",
        "",
        spec.description_preview or _cell(spec.description),
        "",
        "| Field | Value |",
        "| --- | --- |",
    ]
    lines += [f"| {_cell(name)} | {_cell(value)} |" for name, value in fields]
    lines += _columns_section(spec)
    rows = (
        [(f, "new") for f in plan.new]
        + [(f, "new version") for f in plan.replaced]
        + [(f, "unchanged") for f in plan.unchanged]
        + [(f, f"held: over {upload_limit_mb} MB, upload by hand") for f in plan.held]
    )
    lines.append("")
    if rows or plan.dictionaries or plan.removed_dictionaries:
        lines += [
            "| Resource | Period | Format | Size | On DataSpace |",
            "| --- | --- | --- | --- | --- |",
        ]
        lines += [
            _resource_row(spec, file, change) for file, change in sorted(rows, key=_by_period)
        ]
        lines += [
            f"| {_cell(d.display_name)} | all | CSV | {_size(d.size)} | {change} |"
            for d, change in plan.dictionaries
        ]
        lines += [
            f"| {_cell(name)} | | CSV | | deleted: the columns no longer need it |"
            for name in plan.removed_dictionaries
        ]
    else:
        lines.append("No files to upload for this dataset.")
    lines += ["", f"DataSpace calls: {_calls(plan)}"]
    if any(op.operation == "addDataset" for op in plan.operations):
        lines += ["", DRAFT_NOTE]
    return lines


def _columns_section(spec: DatasetSpec) -> list[str]:
    if not spec.columns:
        return []
    rows = [f"| {_cell(column.name)} | {_cell(column.text)} |" for column in spec.columns]
    return [
        "",
        "<details>",
        f"<summary>What DataSpace shows beside each column ({len(spec.columns)})</summary>",
        "",
        "| Column | Description |",
        "| --- | --- |",
        *rows,
        "",
        "</details>",
    ]


def _resource_row(spec: DatasetSpec, file: FileSpec, change: str) -> str:
    name = spec.resource_display_name(file.period_label, file.part)
    period = file.period_label + (f" ({file.part})" if file.part else "")
    return f"| {_cell(name)} | {_cell(period)} | {file.format} | {_size(file.size)} | {change} |"


def _calls(plan: DatasetPlan) -> str:
    if not plan.operations:
        return "none"
    counts = Counter(op.operation for op in plan.operations)
    order = list(dict.fromkeys(op.operation for op in plan.operations))
    return " → ".join(name if counts[name] == 1 else f"{name} ×{counts[name]}" for name in order)


def _by_period(row: tuple[FileSpec, str]) -> tuple[str, str]:
    return (row[0].period, row[0].part or "")


def _size(size: int) -> str:
    if size < KB * KB:
        return f"{size / KB:.1f} KB"
    return f"{size / (KB * KB):.1f} MB"


def _cell(value: str) -> str:
    return " ".join(value.split()).replace("|", "\\|")
