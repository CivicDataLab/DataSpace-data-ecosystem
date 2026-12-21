"""
Build the HMIS state-level workbook from a blank template.

    uv run python prepared_batches/hmis-state-level/build_workbook.py OUT.xlsx DATA_FOLDER

Run it from cds_bulk_uploader/. DATA_FOLDER is nic-metadata-cleaning's
data/platform_upload/hmis_itemwise_state_level, which holds manifest.csv and publish/.

It writes the batch, datasets and files sheets, reads the files' column names the way
`cds-bulk columns` does, describes all 502 columns, and stops if a dataset's description
would be over DataSpace's 1,000 characters. The result is the workbook uploaded to
production on 2026-12-21 (README.md beside this script says how it was decided).
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import click
import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

from cds_bulk import fill
from cds_bulk.batch import build_batch
from cds_bulk.description import render_description
from cds_bulk.paths import POLICY_FILE, REFERENCE_FILE
from cds_bulk.policy import load_policy
from cds_bulk.template import write_template
from cds_bulk.workbook import read_workbook
from cds_runner.reference import load_reference

MAX_DESCRIPTION_CHARS = 1000

BATCH = {
    "project": "ogd-hmis-2026",
    "publisher": "Department of Health and Family Welfare, Ministry of Health and Family Welfare",
    "source_website": "https://nrhm-mis.nic.in/hmisreports/frmstandard_reports.aspx",
    "license": "GOVERNMENT_OPEN_DATA_LICENSE",
    "sector_1": "Urban Development",
    "geographies": "India",
    "tags": "hmis; health management information system; maternal health; child health; "
    "immunisation; family planning; health facilities",
    "smallest_unit": "state",
    "frequency": "not updated",
}

# The datasets' texts: short, because the description DataSpace gets must fit 1,000 characters.
HMIS = "Health Management Information System (HMIS) figures by state"
TOPICS = "on maternal and child health, family planning, patient services, stocks and deaths"
SPLIT = "by public, private, urban and rural facilities"
PROVISIONAL = "All figures are marked provisional."
RUNNING = "Never add months: each is a running total."
ANDHRA = "Undivided Andhra Pradesh until 2013-14; Andhra Pradesh and Telangana from 2014-15."
SPLITS = "Total is public plus private, or urban plus rural."
NA_NEW = "NA (not available): rare in totals, common in splits."
JOINED = "Joined from {} monthly data.gov.in files, with year, month, period and source file added."


@dataclass(frozen=True)
class Dataset:
    key: str
    basis: str  # monthly or cumulative
    first: str  # the first financial year, 2008-09
    last: str  # the last financial year, 2016-17
    files_joined: int
    summary: str
    caveats: tuple[str, ...]

    @property
    def span(self) -> str:
        return f"{self.first}_to_{self.last}"


DATASETS = (
    Dataset(
        key="hmis-state-monthly-2008-09-to-2016-17",
        basis="monthly",
        first="2008-09",
        last="2016-17",
        files_joined=108,
        summary=f"Monthly {HMIS}, {TOPICS}.",
        caveats=(
            PROVISIONAL,
            "NA (not available): half of 2008-09, a fifth from 2011-12.",
            ANDHRA,
            "Six items start in 2015-16.",
        ),
    ),
    Dataset(
        key="hmis-state-cumulative-2008-09-to-2016-17",
        basis="cumulative",
        first="2008-09",
        last="2016-17",
        files_joined=108,
        summary=f"{HMIS}, as running totals from April, {TOPICS}.",
        caveats=(
            RUNNING,
            PROVISIONAL,
            "NA (not available): half of 2008-09, a sixth from 2011-12.",
            ANDHRA,
        ),
    ),
    Dataset(
        key="hmis-state-monthly-2017-18-to-2019-20",
        basis="monthly",
        first="2017-18",
        last="2019-20",
        files_joined=36,
        summary=f"Monthly {HMIS}, {SPLIT}, {TOPICS}.",
        caveats=(PROVISIONAL, SPLITS, NA_NEW),
    ),
    Dataset(
        key="hmis-state-cumulative-2017-18-to-2019-20",
        basis="cumulative",
        first="2017-18",
        last="2019-20",
        files_joined=36,
        summary=f"{HMIS}, as running totals from April, {SPLIT}, {TOPICS}.",
        caveats=(RUNNING, PROVISIONAL, SPLITS, NA_NEW),
    ),
)


def dataset_row(dataset: Dataset) -> dict[str, object]:
    return {
        "key": dataset.key,
        "title": (
            f"HMIS health indicators by state, {dataset.basis} ({dataset.first} to {dataset.last})"
        ),
        "summary": dataset.summary,
        "method": JOINED.format(dataset.files_joined),
        "caveats": "\n".join(dataset.caveats),
        "coverage_start": f"FY{dataset.first}",
        "coverage_end": f"FY{dataset.last}",
        "resource_name": (
            f"HMIS health indicators by state, {dataset.basis}, {dataset.first} to {{period}}"
        ),
        "files_expected": 1,
    }


def file_row(dataset: Dataset) -> dict[str, object]:
    return {
        "dataset_key": dataset.key,
        "file": f"publish/hmis_itemwise_state_level_{dataset.basis}_{dataset.span}.csv",
        "period": f"FY{dataset.last}",
    }


# The columns. Every meaning below is from the source's own labels, or from what the files show.
NA = "NA where not available."
PLACE_NAMES = {
    "A & N Islands": "the Andaman and Nicobar Islands",
    "Dadra & Nagar Haveli": "Dadra and Nagar Haveli",
    "Daman & Diu": "Daman and Diu",
    "Jammu & Kashmir": "Jammu and Kashmir",
    "All India": "India as a whole",
}
FACILITIES = {
    "Public [A]": "from public facilities",
    "Private [B]": "from private facilities",
    "Urban [C]": "from urban facilities",
    "Rural [D]": "from rural facilities",
}
NEW_STATE_COLUMN = re.compile(
    r"State - (.+?) - (Total \[\(A\+B\) or \(C\+D\)\]|Public \[A\]|Private \[B\]|Urban \[C\]"
    r"|Rural \[D\])"
)
OLD_STATE_COLUMN = re.compile(r"State - (.+)")


@dataclass(frozen=True)
class ColumnText:
    description: str
    type: str
    key: str  # yes or no
    notes: str | None = None


def place(name: str) -> str:
    if name.startswith("M/O "):
        return f"reported under the Ministry of {name[4:]} (listed among the states by the source)"
    return f"for {PLACE_NAMES.get(name, name)}"


def old_state(name: str) -> str:
    if name == "Andhra Pradesh Old":
        return (
            "Figure for undivided Andhra Pradesh for the item in the row, until 2013-14; blank "
            f"from 2014-15. {NA}"
        )
    if name in ("Andhra Pradesh", "Telangana"):
        return f"Figure for {name} for the item in the row, from 2014-15; blank before. {NA}"
    return f"Figure {place(name)} for the item in the row; {NA}"


def new_state(name: str, split: str) -> str:
    where = place(name)
    if split.startswith("Total"):
        return (
            f"Total {where} for the item in the row: public plus private facilities, or urban plus "
            f"rural facilities, as the source defines it; {NA}"
        )
    return f"Figure {where}, {FACILITIES[split]}, for the item in the row; {NA}"


def describe(key: str, name: str) -> ColumnText:
    cumulative = "-cumulative-" in key
    old = key.endswith("2008-09-to-2016-17")
    if name == "Financial_Year":
        return ColumnText(
            "Financial year (April to March) the figures belong to, such as 2008-09.", "text", "no"
        )
    if name == "Month":
        text = (
            "Month up to which the figures are counted, from April of the financial year."
            if cumulative
            else "Month of the financial year the figures are for."
        )
        return ColumnText(text, "text", "no")
    if name == "Period":
        text = (
            "Calendar year and month up to which the figures are counted, written YYYY-MM."
            if cumulative
            else "Calendar year and month the figures are for, written YYYY-MM."
        )
        status = "September 2015 to March 2019" if old else "March 2019 to November 2020"
        notes = f"The source marks all figures provisional, as they stood on dates from {status}."
        return ColumnText(text, "text", "yes", notes)
    if name == "Indicator":
        example = "M1 [Ante Natal Care Services ANC]" if old else "M1 [Ante Natal Care (ANC)]"
        section_note = (
            "Headed District in the source files, though it holds the section of the format."
            if old
            else None
        )
        return ColumnText(
            f"Section of the HMIS reporting format the item belongs to, such as {example}.",
            "text",
            "no",
            section_note,
        )
    if name == "S.No.":
        notes = (
            "Text, not a number: 10.1 and 10.10 are different items. Six items start in 2015-16."
            if old
            else "Text, not a number: 10.1 and 10.10 are different items. The items and their "
            "numbers differ from those used until 2016-17. Quotes around the 2019-20 numbers "
            "were removed, and 2017-18 and 2018-19 numbers that had lost a trailing zero were "
            "restored from the matching 2019-20 rows."
        )
        return ColumnText(
            "Serial number of the item in the HMIS reporting format, such as 1.1 or 1.1.1.",
            "text",
            "yes",
            notes,
        )
    if name == "Parameters":
        return ColumnText(
            "The item reported, as the HMIS reporting format words it, such as the total number "
            "of pregnant women registered for antenatal care.",
            "text",
            "no",
        )
    if name == "Type":
        text = (
            "Breakdown of the item, such as an age group, tested or positive, or a step of the "
            "stock count; TOTAL where the item has none."
            if old
            else "Step of the stock count for stock items, from the balance from the previous "
            "month to the total stock; TOTAL for every other item."
        )
        return ColumnText(
            text, "text", "yes", "Some stock figures, mostly total stock, are below zero."
        )
    if name == "source_uuid":
        files = 108 if old else 36
        return ColumnText(
            "Identifier of the data.gov.in file the row was taken from.",
            "text",
            "no",
            f"The table joins the {files} monthly files the source published on data.gov.in.",
        )
    if match := NEW_STATE_COLUMN.fullmatch(name):
        return ColumnText(new_state(match[1], match[2]), "integer", "no")
    if old and (match := OLD_STATE_COLUMN.fullmatch(name)):
        return ColumnText(old_state(match[1]), "integer", "no")
    raise SystemExit(f"no description for {key} / {name}")


def columns_of(ws: Worksheet) -> dict[str, int]:
    return {str(cell.value): cell.column for cell in ws[1] if cell.value}


def write_rows(ws: Worksheet, rows: list[dict[str, object]]) -> None:
    columns = columns_of(ws)
    for number, row in enumerate(rows, start=2):
        for name, value in row.items():
            ws.cell(row=number, column=columns[name]).value = value


def fill_sheets(out: Path, data_folder: Path) -> None:
    workbook = openpyxl.load_workbook(out)
    ws = workbook["batch"]
    rows = {ws.cell(row=number, column=1).value: number for number in range(2, ws.max_row + 1)}
    for name, value in {**BATCH, "data_folder": str(data_folder)}.items():
        ws.cell(row=rows[name], column=2).value = value
    write_rows(workbook["datasets"], [dataset_row(dataset) for dataset in DATASETS])
    write_rows(workbook["files"], [file_row(dataset) for dataset in DATASETS])
    workbook.save(out)


def describe_columns(out: Path) -> int:
    workbook = openpyxl.load_workbook(out)
    ws = workbook["columns"]
    columns = columns_of(ws)
    described = 0
    for number in range(2, ws.max_row + 1):
        key = ws.cell(row=number, column=columns["dataset_key"]).value
        if not key:
            continue
        text = describe(str(key), str(ws.cell(row=number, column=columns["name"]).value))
        for name in ("description", "type", "key", "notes"):
            ws.cell(row=number, column=columns[name]).value = getattr(text, name)
        described += 1
    workbook.save(out)
    return described


def description_sizes(out: Path) -> dict[str, int]:
    raw, problems = read_workbook(out)
    if raw is None:
        raise SystemExit(f"{out} cannot be read: {problems}")
    batch, _ = build_batch(raw)
    reference, policy = load_reference(REFERENCE_FILE), load_policy(POLICY_FILE)
    return {
        dataset.key: len(render_description(dataset, reference, policy).html)
        for dataset in batch.datasets
    }


def main(out: Path, data_folder: Path) -> None:
    if out.exists():
        raise SystemExit(f"{out} exists; remove it or choose another name")
    if not (data_folder / "publish").is_dir():
        raise SystemExit(f"{data_folder} has no publish/ folder")
    write_template(out, load_reference(REFERENCE_FILE))
    fill_sheets(out, data_folder.resolve())
    added = fill.columns(out)
    if added.unreadable:
        raise SystemExit(f"unreadable files: {added.unreadable}")
    out.with_name(out.name + ".bak").unlink(missing_ok=True)  # fill.columns' copy of the build
    described = describe_columns(out)
    sizes = description_sizes(out)
    for key, size in sizes.items():
        click.echo(f"{key}: description {size} characters")
    click.echo(f"{out}: {len(DATASETS)} datasets, {described} columns described")
    if max(sizes.values()) > MAX_DESCRIPTION_CHARS:
        raise SystemExit(f"a description is over DataSpace's {MAX_DESCRIPTION_CHARS} characters")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
