"""
The workbook's layout: every sheet, every column, what goes in it and how it is checked.

This is the one place the layout is written down. The template writer (template.py), the
reader (workbook.py), the rules (rules.py) and the reference table in
docs/filling-the-sheet.md all come from here, so they cannot drift apart.
`python -m cds_bulk.sheet_schema` prints that table.

Sheets:
  batch     settings for the whole workbook, and defaults for any blank dataset cell
  datasets  one row per dataset on DataSpace
  files     one row per file: which dataset, which period (and part)
  columns   one row per column of the datasets' tables: what DataSpace shows beside it,
            and the dataset's data dictionary
  lists     (hidden) the names the dropdowns offer, from dataspace/reference.json
  README    how to fill it in
"""

from dataclasses import dataclass, field

LIST_SEPARATOR = ";"

FREQUENCIES = ("daily", "weekly", "monthly", "quarterly", "annual", "irregular", "not updated")
NOT_UPDATED = "not updated"
TIME_STEPS = ("daily", "weekly", "monthly", "quarterly", "annual")
SMALLEST_UNITS = (
    "country", "state", "district", "sub-district", "block", "gram panchayat", "village",
    "city", "ward", "constituency", "station", "facility",
)  # fmt: skip
LANGUAGES = (
    "English", "Assamese", "Bengali", "Bodo", "Dogri", "Gujarati", "Hindi", "Kannada", "Kashmiri",
    "Konkani", "Maithili", "Malayalam", "Manipuri", "Marathi", "Nepali", "Odia", "Punjabi",
    "Sanskrit", "Santali", "Sindhi", "Tamil", "Telugu", "Urdu",
)  # fmt: skip
COLUMN_TYPES = ("text", "integer", "decimal", "date", "timestamp", "boolean", "geometry")
YES_NO = ("yes", "no")


@dataclass(frozen=True)
class Column:
    """One column of a sheet."""

    name: str
    help: str
    example: str = ""
    # Blank is an error (after the batch defaults are applied, for dataset columns).
    required: bool = False
    # An identifier or a period: the template formats it as Text, and the reader refuses a
    # date or a fraction that Excel made of it.
    text: bool = False
    # Several values separated by LIST_SEPARATOR.
    multi: bool = False
    # The list in the `lists` sheet its dropdown offers.
    choices: str | None = None
    # A blank cell takes the value from the batch sheet.
    defaultable: bool = False
    width: int = 18


@dataclass(frozen=True)
class Sheet:
    name: str
    help: str
    columns: tuple[Column, ...] = field(default_factory=tuple)

    def column(self, name: str) -> Column:
        return next(column for column in self.columns if column.name == name)

    @property
    def names(self) -> list[str]:
        return [column.name for column in self.columns]


BATCH = Sheet(
    "batch",
    "Settings for the whole workbook (setting in column A, value in column B). Any dataset "
    "column marked 'default allowed' can also be set here: a dataset row that leaves it blank "
    "takes this value.",
    (
        Column(
            "project",
            "A short kebab-case name for this collection of datasets, such as "
            "'state-budgets-2026'. It becomes part of every dataset's Source identifier "
            "(dataspace-bulk/<project>/<key>), which is how a re-upload finds the datasets "
            "already on DataSpace. Never change it after the first upload.",
            "example-rainfall",
            required=True,
            text=True,
        ),
        Column(
            "data_folder",
            "The folder the `file` paths in the files sheet are relative to. Blank: the folder "
            "this workbook is in. A relative path is taken from the workbook's folder.",
            "data",
        ),
    ),
)

DATASETS = Sheet(
    "datasets",
    "One row per dataset. A dataset is one measure or record type from one publisher; its "
    "periods (and parts) are its files.",
    (
        Column(
            "key",
            "kebab-case, unique in this workbook, at most 80 characters. It identifies the "
            "dataset for ever: never change it after the first upload.",
            "rainfall-district-annual",
            required=True,
            text=True,
            width=26,
        ),
        Column(
            "title",
            "What it measures, where, and how often: 'Annual rainfall by district, Kerala'. "
            "60 characters or fewer, sentence case, no full stop, abbreviations spelt out, no "
            "year in the title of a dataset that keeps updating.",
            "Annual rainfall by district, Kerala",
            required=True,
            width=36,
        ),
        Column(
            "summary",
            "One to three sentences, 50 to 400 characters: what the data contains, of what, "
            "broken down how, and why it was compiled when the source says so. No column names, "
            "no 'this dataset provides'.",
            "Annual rainfall in millimetres for each district of Kerala, from the state's rain "
            "gauge network.",
            required=True,
            width=50,
        ),
        Column(
            "method",
            "Only when the data was changed beyond its file format (renamed columns, "
            "converted units, joined tables): what was changed and how, 400 characters or "
            "fewer.",
            defaultable=True,
            width=30,
        ),
        Column(
            "caveats",
            "What would mislead someone who didn't know it: breaks in the series, missing "
            "periods or places, provisional figures. One per line in the cell (Alt+Enter), at "
            "most five, each one sentence of 200 characters or fewer.",
            "Districts formed after 2015 are reported with their parent district.",
            width=40,
        ),
        Column(
            "publisher",
            "The organisation that produced the data, as it names itself (department and "
            "ministry, or the office). Not the website, and not CivicDataLab.",
            "Department of Economics and Statistics, Government of Kerala",
            defaultable=True,
            width=30,
        ),
        Column(
            "source_website",
            "The page a person would visit for this data (not a file link). It becomes the "
            "'Source Website' item and the description's Source link.",
            "https://ecostat.kerala.gov.in/",
            required=True,
            defaultable=True,
            width=30,
        ),
        Column(
            "license",
            "The licence the source states, as DataSpace names it (dropdown). Never guess: a "
            "source with no licence or conflicting ones needs a decision first.",
            "GOVERNMENT_OPEN_DATA_LICENSE",
            required=True,
            choices="licenses",
            defaultable=True,
            width=30,
        ),
        Column(
            "sector_1",
            "The sector the dataset clearly belongs to, exactly as DataSpace names it (dropdown).",
            "Environment",
            required=True,
            choices="sectors",
            defaultable=True,
        ),
        Column(
            "sector_2",
            "A second sector, only if it clearly belongs there too.",
            choices="sectors",
            defaultable=True,
        ),
        Column(
            "sector_3",
            "A third sector, only if it clearly belongs there too.",
            choices="sectors",
            defaultable=True,
        ),
        Column(
            "geographies",
            "The places that together cover all of the data, exactly as DataSpace names them "
            "(see the lists sheet), separated by ';'. 'India' for all-India data; each state "
            "for state-wise data. DataSpace has no districts yet: name the state, and the "
            "districts under 'districts'.",
            "Kerala",
            required=True,
            multi=True,
            defaultable=True,
            width=24,
        ),
        Column(
            "tags",
            "Three to eight lowercase words or phrases people would search for, separated by "
            "';': variables, topics, acronyms. Not a sector's name. Reuse DataSpace's spelling "
            "when it has the tag.",
            "rainfall; monsoon; rain gauge",
            required=True,
            multi=True,
            defaultable=True,
            width=30,
        ),
        Column(
            "smallest_unit",
            "The smallest place one row describes (dropdown), or a grid with its size "
            "('100 m grid').",
            "district",
            choices="smallest_units",
            defaultable=True,
        ),
        Column(
            "districts",
            "District-level data only: the districts covered, separated by ';'.",
            multi=True,
            defaultable=True,
            width=24,
        ),
        Column(
            "frequency",
            "How often the publisher adds new data (dropdown); 'not updated' for a finished "
            "series.",
            "annual",
            choices="frequencies",
            defaultable=True,
        ),
        Column(
            "coverage_start",
            "The first period the source has, written as a period (see the files sheet): "
            "2024, FY2023-24, 2024-Q1, 2024-01 or 2024-01-15.",
            "2015",
            text=True,
            defaultable=True,
        ),
        Column(
            "coverage_end",
            "Only when frequency is 'not updated': the last period.",
            text=True,
            defaultable=True,
        ),
        Column(
            "time_step",
            "The time one row covers, when the files' periods don't say it (daily readings in "
            "yearly files).",
            choices="time_steps",
            defaultable=True,
        ),
        Column(
            "languages",
            "Only when text values are in an Indian script: the languages, separated by ';'.",
            multi=True,
            defaultable=True,
        ),
        Column(
            "date_of_creation",
            "Only when the source states when the data was created or first released: "
            "YYYY-MM-DD. Never today's date.",
            text=True,
            defaultable=True,
        ),
        Column(
            "resource_name",
            "The name each file gets on DataSpace, with {period} (and {part} when files have "
            "parts): 'Rainfall by district, {period}'.",
            "Rainfall by district, {period}",
            required=True,
            defaultable=True,
            width=30,
        ),
        Column(
            "folder",
            "Optional: a folder (relative to data_folder) holding this dataset's files. "
            "`cds-bulk scan` lists the files in it into the files sheet.",
            "rainfall",
            width=20,
        ),
        Column(
            "files_expected",
            "Optional: how many files this dataset should have. `cds-bulk check` stops when the "
            "files sheet lists a different number.",
            "3",
        ),
    ),
)

FILES = Sheet(
    "files",
    "One row per file. Each (period, part) is one resource of its dataset on DataSpace.",
    (
        Column(
            "dataset_key",
            "The key of the dataset this file belongs to.",
            "rainfall-district-annual",
            required=True,
            text=True,
            width=26,
        ),
        Column(
            "file",
            "The file's path, relative to data_folder (batch sheet).",
            "rainfall/rainfall_2023.csv",
            required=True,
            width=36,
        ),
        Column(
            "period",
            "The period the data in this file describes, as the source labels it, written in "
            "the canonical form: 2024 (a year), FY2023-24 (a financial year), 2024-Q1, "
            "FY2024-25-Q1, 2024-01 (a month) or 2024-01-15 (a day). For a one-off snapshot, "
            "the year (or date) the data is about. Never today's date or the upload date.",
            "2023",
            required=True,
            text=True,
        ),
        Column(
            "part",
            "Only when a dataset has several files for one period (one per state, say): a "
            "short kebab-case name for this one, such as 'kerala'.",
            text=True,
        ),
        Column(
            "source_url",
            "The page this file came from. Blank: the dataset's source_website.",
            width=30,
        ),
    ),
)

COLUMNS = Sheet(
    "columns",
    "One row per column of a dataset's tables. DataSpace shows the description beside each "
    "column, and the rows become the dataset's data dictionary. `cds-bulk columns` lists the "
    "columns it finds in the files, for you to describe.",
    (
        Column(
            "dataset_key",
            "The key of the dataset whose files have this column.",
            "rainfall-district-annual",
            required=True,
            text=True,
            width=26,
        ),
        Column(
            "name",
            "The column exactly as DataSpace reads it: a CSV's header, a spreadsheet's first "
            "row on its first sheet, a JSON list's keys.",
            "rainfall_mm",
            required=True,
            width=22,
        ),
        Column(
            "description",
            "One plain sentence saying what the column holds, from the source's own glossary "
            "where it has one. When the source never explains it, write 'Not explained by the "
            "source.'",
            "Total rainfall recorded in the year.",
            width=40,
        ),
        Column(
            "type",
            "For the data dictionary (dropdown): text, integer, decimal, date, timestamp, "
            "boolean or geometry.",
            "decimal",
            choices="column_types",
        ),
        Column(
            "unit",
            "The unit as the source states it or the file labels it. Never inferred from the "
            "values.",
            "mm",
        ),
        Column(
            "allowed_values",
            "Only when the source fixes them: a range such as 0–100, or labels separated by ';'.",
        ),
        Column(
            "key",
            "yes for the column(s) that together identify one row (district and year, say).",
            "no",
            choices="yes_no",
        ),
        Column("notes", "Anything else a user needs to know about the column.", width=30),
        Column(
            "from",
            "Only when the source added the column later: the first period whose files have it.",
            text=True,
        ),
        Column(
            "until",
            "Only when the source dropped the column: the last period whose files have it.",
            text=True,
        ),
    ),
)

SHEETS = (BATCH, DATASETS, FILES, COLUMNS)
LISTS_SHEET = "lists"
README_SHEET = "README"


def defaultable_columns() -> list[Column]:
    return [column for column in DATASETS.columns if column.defaultable]


def reference_table() -> str:
    """The markdown reference for docs/filling-the-sheet.md, generated from the layout."""
    lines: list[str] = []
    for sheet in SHEETS:
        lines += [f"### `{sheet.name}`", "", sheet.help, ""]
        lines += ["| Column | Required | What to write | Example |", "| --- | --- | --- | --- |"]
        for column in sheet.columns:
            needs = "yes" if column.required else ""
            notes = []
            if column.multi:
                notes.append("several, separated by `;`")
            if column.choices:
                notes.append("dropdown")
            if column.defaultable:
                notes.append("default allowed")
            if column.text:
                notes.append("format as Text")
            extra = f" _({'; '.join(notes)})_" if notes else ""
            example = f"`{column.example}`" if column.example else ""
            lines.append(f"| `{column.name}` | {needs} | {_cell(column.help)}{extra} | {example} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


if __name__ == "__main__":
    print(reference_table(), end="")  # noqa: T201
