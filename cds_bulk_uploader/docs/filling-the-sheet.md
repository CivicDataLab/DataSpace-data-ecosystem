# Filling in the workbook

The workbook is what DataSpace shows. Its rules follow the data team's *CivicDataSpace: Data uploading
guidelines* (v2, October 2026), as the scrapers' `metadata.yaml` does. `cds-bulk check` checks every rule that
can be checked. It checks names against DataSpace's own lists (`dataspace/reference.json`) and CDL's policy
(`dataspace/policy.yaml`), and reports every problem at its cell.

- **Errors (✗) stop the upload.** They are DataSpace's limits and CDL's policy: a licence, 1–3 sectors, at
  least one geography, 3–8 tags, a Source Website, names DataSpace knows, a description that fits 1,000
  characters, a title of its own, files that exist and are what their names say.
- **Warnings (!) are the guidelines.** They cover title length and style, summary length, missing details and
  undescribed columns. The data team reviews every draft before publishing it, so read each warning and fix
  what you can.

The rules themselves, each marked with what enforces it, are in [metadata-rules.md](metadata-rules.md).

**Write for someone browsing DataSpace** who is deciding whether this is the data they need. Quote nothing you
haven't seen on the source, and never fill a gap with a guess. When the source doesn't say, leave the optional
cell blank.

## Start

```sh
uv run cds-bulk template batches/my-batch.xlsx     # a blank workbook (batches/ is git-ignored)
```

Open it in Excel or LibreOffice. A Google Sheet works too: download it as `.xlsx`. It has four sheets to fill
in, plus a README and a hidden `lists` sheet the dropdowns read from.

1. **`batch`**: set `project` and `data_folder`. Then set once anything every dataset shares (licence,
   publisher, sectors, geographies, frequency, source website…). A dataset row that leaves a cell blank takes
   the batch value. A list on a dataset (geographies, tags, districts, languages) **replaces** the batch's list;
   setting any of `sector_1`–`sector_3` on a dataset replaces the batch's sectors.
2. **`datasets`**: one row per dataset.
3. **`files`**: one row per file. `uv run cds-bulk scan <workbook>` fills it from each dataset's `folder` and
   reads periods from file names (`rainfall_2023.csv` → `2023`). Check every period it fills in.
4. **`columns`**: one row per column of the tables. `uv run cds-bulk columns <workbook>` lists them; you write
   what each holds.

`scan` and `columns` only add rows, and keep the workbook as it was in `<name>.xlsx.bak`. Close the workbook in
Excel before running them, or Excel will save over their rows.

## What a dataset is

A dataset is **one measure or record type from one publisher**: annual rainfall by district; the state budget's
expenditure by head. Its files are its **periods**: one file per year, month or quarter. When a period comes in
several files (one per state, say), each file of that period gets a **part** (`kerala`, `bihar`).

A one-off table is a dataset with one file. Its period is the year (or date) the data is about.

`key` and `project` identify the dataset on DataSpace for ever. The upload writes
`dataspace-bulk/<project>/<key>` into the dataset's `Source identifier`, which is how a later upload finds it
again. Never change either once uploaded: a changed key makes a new dataset.

## Periods

Write each period the way the source labels it, in one of these forms:

| The data is for | Write |
| --- | --- |
| a calendar year | `2024` |
| a financial year (April–March) | `FY2023-24` |
| a quarter | `2024-Q1`, or `FY2024-25-Q1` for a financial-year quarter |
| a month | `2024-01` |
| a day | `2024-01-15` |

A period is **when the data is about**, never today's date or the day you upload. Excel turns `2024-01` into a
date and `2024` into a number unless the column is formatted as Text. The template formats these columns as
Text. If you paste into them, paste values only (Ctrl+Shift+V) so the format stays. `check` stops at any period
Excel changed and names the cell.

## Title

Say what it measures, where, and how often: `Annual rainfall by district, Kerala`, `Consumer Price Index, All
India (monthly)`. For a finished series (`frequency` = `not updated`), say which years too:
`District-wise rainfall in Bihar (2000–2020)`.

- **No year in the title of a dataset that keeps updating.** The title would go out of date; the description
  shows the period.
- 60 characters or fewer, sentence case (names keep their capitals), abbreviations spelt out (`Consumer Price
  Index`, not `CPI`; put `cpi` in the tags), and no full stop.
- No special characters except brackets and dashes (an en dash `–` for ranges).
- **Its own title.** Two datasets in one workbook with the same title is an error. The upload also holds back a
  new dataset whose title CivicDataLab's organisation already has on DataSpace, whoever uploaded it, so no
  dataset is put there twice.

## The description

You don't write DataSpace's description. `cds-bulk` writes it from the `summary`, `method` and `caveats` you
write, plus the details (publisher, smallest unit, coverage, frequency, time step, source). It comes out as
paragraphs of sentences, never a list: the summary; the details; **How it was made:** the method; **Before you use
it:** the caveats. The whole of it must fit DataSpace's 1,000 characters, formatting included. `check` says by how much it is over, and `preview` shows
it.

- **`summary`**: one to three sentences, 50 to 400 characters. Say what the data contains: what is counted or
  measured, of what, broken down how. Use the words a person would search for. Say why it was compiled only
  when the source says.
- **`method`**: fill this only when the data was changed beyond its file format (renamed columns, converted
  units, joined or reshaped tables). Say what changed and how, in 400 characters or fewer.
- **`caveats`**: up to five, one per line in the cell (Alt+Enter), each a sentence of 200 characters or fewer.
  Include only what would **mislead someone who didn't know it**: a break in the series, missing periods or
  places, provisional figures, parts that don't add up, zeros where numbers belong. State what you saw; never
  guess at the reason.

None of these may hold:

- column names or codes from the files;
- how the data was fetched;
- file trivia;
- guesses ("appears to", "probably");
- what DataSpace already shows (the licence, the source link, sectors, the list of files);
- marketing ("comprehensive", "this dataset provides").

The details:

| Column | What to write |
| --- | --- |
| `publisher` | The organisation that produced the data, as it names itself (department and ministry). Not the website, not CivicDataLab |
| `smallest_unit` | The smallest place one row describes (dropdown), or a grid with its size (`100 m grid`) |
| `frequency` | How often the publisher adds data (dropdown), or `not updated` for a finished series |
| `coverage_start` | The first period the **source** has, as a period |
| `coverage_end` | Only for `not updated`: the last period |
| `time_step` | The time one row covers, when the file periods don't say it (daily readings in yearly files) |
| `districts` | District-level data only: the districts covered (DataSpace offers no districts yet) |
| `languages` | Only when text values are in an Indian script |

## Tags, sectors, geographies, licence

- **Tags:** three to eight, lowercase, 50 characters or fewer, separated by `;`. Use the variables, topics or
  acronyms people search for (`rainfall`, `crop loss`, `cpi`). Never use a sector's name. Reuse DataSpace's
  spelling where it has the tag: the `lists` sheet shows the existing tags.
- **Sectors:** one to three that the dataset clearly belongs to, chosen from the dropdown. When DataSpace
  exports metadata, each sector becomes an EU data theme, so choose carefully.
- **Geographies:** the places that together cover all the data, exactly as DataSpace names them (the `lists`
  sheet), separated by `;`. Use `India` for all-India data, and every state for state-wise data. For district
  data, name the state, and list the districts under `districts`.
- **Licence:** the one the source states, from the dropdown. Common ones:

  | The source states | `license` |
  | --- | --- |
  | Government Open Data License – India (all of data.gov.in) | `GOVERNMENT_OPEN_DATA_LICENSE` |
  | CC BY 4.0 | `CC_BY_4_0_ATTRIBUTION` |
  | CC BY-SA 4.0 | `CC_BY_SA_4_0_ATTRIBUTION_SHARE_ALIKE` |
  | CC BY-NC 4.0 | `CC_BY_NC_4_0` |
  | CC0 1.0 | `CC0_1_0` |
  | ODbL | `OPEN_DATABASE_LICENSE` |

  **Never guess, and never choose between licences that conflict.** A source with no licence, or with
  conflicting ones, needs a decision from the data team first. Don't upload it.

## Source website and date of creation

- **`source_website`:** the page a person would visit, not a file link. It becomes the `Source Website` item
  and the description's Source link. A file's own `source_url` (files sheet) defaults to it.
- **`date_of_creation`:** only when the source states when the data was created or first released, written as
  `YYYY-MM-DD`. Never today's date.
- You never write `Source identifier`. The upload adds it.

## resource_name

Each file's resource on DataSpace is named for what it holds: `Rainfall by district, {period}`. When files have
parts, include the part: `Rainfall, {part}, {period}`. `{period}` prints as DataSpace shows it (2023-24, January
2024). The upload adds the data dictionary as its own resource.

## Columns

Describe every column of the tables. DataSpace shows each description beside its column. The upload also adds a
**data dictionary** to the dataset: a CSV with one row per column, built from this sheet.

- **`name`**: exactly as DataSpace reads it: a CSV's header, a spreadsheet's first row on its first sheet.
- **`description`**: one plain sentence saying what the column holds, taken from the source's own glossary
  where it has one. When the source never explains a column and its meaning isn't plain from the files, write
  `Not explained by the source.` A column with no description shows nothing on DataSpace.
- **`unit`**: as the source states it or the header labels it. Never infer a currency or a scale (lakh, crore)
  from the values.
- **`key`**: `yes` on the column(s) that together identify a row (district and year).
- **`allowed_values`**: only when the source fixes them.
- **`from`** / **`until`**: only when the source added or dropped the column partway through.

`check` warns about columns in the files that the sheet doesn't describe, and about described columns that no
file has.

## Files

`check` checks each file the way DataSpace will see it:

- it exists and is not empty;
- it is a format DataSpace takes (CSV, XLSX, XLS, JSON, XML, PDF, ZIP);
- its content matches its extension, so a web error page saved as `.csv` is stopped;
- it isn't a damaged archive.

It also reads each table's columns. A file over the upload limit (50 MB unless `DATASPACE_MAX_UPLOAD_MB` says
otherwise) is **held**: the rest of its dataset uploads, and you upload that file by hand on DataSpace's
website.

## Checking your work

```sh
uv run cds-bulk check batches/my-batch.xlsx     # every problem, at its cell
uv run cds-bulk preview batches/my-batch.xlsx   # the description, the columns and the files, as DataSpace will show them
```

## Every column

Generated from `cds_bulk/sheet_schema.py`, the same definitions the template and `check` use. After changing
that module, refresh this table with `uv run python -m cds_bulk.sheet_schema`.

<!-- columns:start -->
### `batch`

Settings for the whole workbook (setting in column A, value in column B). Any dataset column marked 'default allowed' can also be set here: a dataset row that leaves it blank takes this value.

| Column | Required | What to write | Example |
| --- | --- | --- | --- |
| `project` | yes | A short kebab-case name for this collection of datasets, such as 'state-budgets-2026'. It becomes part of every dataset's Source identifier (dataspace-bulk/<project>/<key>), which is how a re-upload finds the datasets already on DataSpace. Never change it after the first upload. _(format as Text)_ | `example-rainfall` |
| `data_folder` |  | The folder the `file` paths in the files sheet are relative to. Blank: the folder this workbook is in. A relative path is taken from the workbook's folder. | `data` |

### `datasets`

One row per dataset. A dataset is one measure or record type from one publisher; its periods (and parts) are its files.

| Column | Required | What to write | Example |
| --- | --- | --- | --- |
| `key` | yes | kebab-case, unique in this workbook, at most 80 characters. It identifies the dataset for ever: never change it after the first upload. _(format as Text)_ | `rainfall-district-annual` |
| `title` | yes | What it measures, where, and how often: 'Annual rainfall by district, Kerala'. 60 characters or fewer, sentence case, no full stop, abbreviations spelt out, no year in the title of a dataset that keeps updating. | `Annual rainfall by district, Kerala` |
| `summary` | yes | One to three sentences, 50 to 400 characters: what the data contains, of what, broken down how, and why it was compiled when the source says so. No column names, no 'this dataset provides'. | `Annual rainfall in millimetres for each district of Kerala, from the state's rain gauge network.` |
| `method` |  | Only when the data was changed beyond its file format (renamed columns, converted units, joined tables): what was changed and how, 400 characters or fewer. _(default allowed)_ |  |
| `caveats` |  | What would mislead someone who didn't know it: breaks in the series, missing periods or places, provisional figures. One per line in the cell (Alt+Enter), at most five, each one sentence of 200 characters or fewer. | `Districts formed after 2015 are reported with their parent district.` |
| `publisher` |  | The organisation that produced the data, as it names itself (department and ministry, or the office). Not the website, and not CivicDataLab. _(default allowed)_ | `Department of Economics and Statistics, Government of Kerala` |
| `source_website` | yes | The page a person would visit for this data (not a file link). It becomes the 'Source Website' item and the description's Source link. _(default allowed)_ | `https://ecostat.kerala.gov.in/` |
| `license` | yes | The licence the source states, as DataSpace names it (dropdown). Never guess: a source with no licence or conflicting ones needs a decision first. _(dropdown; default allowed)_ | `GOVERNMENT_OPEN_DATA_LICENSE` |
| `sector_1` | yes | The sector the dataset clearly belongs to, exactly as DataSpace names it (dropdown). _(dropdown; default allowed)_ | `Environment` |
| `sector_2` |  | A second sector, only if it clearly belongs there too. _(dropdown; default allowed)_ |  |
| `sector_3` |  | A third sector, only if it clearly belongs there too. _(dropdown; default allowed)_ |  |
| `geographies` | yes | The places that together cover all of the data, exactly as DataSpace names them (see the lists sheet), separated by ';'. 'India' for all-India data; each state for state-wise data. DataSpace has no districts yet: name the state, and the districts under 'districts'. _(several, separated by `;`; default allowed)_ | `Kerala` |
| `tags` | yes | Three to eight lowercase words or phrases people would search for, separated by ';': variables, topics, acronyms. Not a sector's name. Reuse DataSpace's spelling when it has the tag. _(several, separated by `;`; default allowed)_ | `rainfall; monsoon; rain gauge` |
| `smallest_unit` |  | The smallest place one row describes (dropdown), or a grid with its size ('100 m grid'). _(dropdown; default allowed)_ | `district` |
| `districts` |  | District-level data only: the districts covered, separated by ';'. _(several, separated by `;`; default allowed)_ |  |
| `frequency` |  | How often the publisher adds new data (dropdown); 'not updated' for a finished series. _(dropdown; default allowed)_ | `annual` |
| `coverage_start` |  | The first period the source has, written as a period (see the files sheet): 2024, FY2023-24, 2024-Q1, 2024-01 or 2024-01-15. _(default allowed; format as Text)_ | `2015` |
| `coverage_end` |  | Only when frequency is 'not updated': the last period. _(default allowed; format as Text)_ |  |
| `time_step` |  | The time one row covers, when the files' periods don't say it (daily readings in yearly files). _(dropdown; default allowed)_ |  |
| `languages` |  | Only when text values are in an Indian script: the languages, separated by ';'. _(several, separated by `;`; default allowed)_ |  |
| `date_of_creation` |  | Only when the source states when the data was created or first released: YYYY-MM-DD. Never today's date. _(default allowed; format as Text)_ |  |
| `resource_name` | yes | The name each file gets on DataSpace, with {period} (and {part} when files have parts): 'Rainfall by district, {period}'. _(default allowed)_ | `Rainfall by district, {period}` |
| `folder` |  | Optional: a folder (relative to data_folder) holding this dataset's files. `cds-bulk scan` lists the files in it into the files sheet. | `rainfall` |
| `files_expected` |  | Optional: how many files this dataset should have. `cds-bulk check` stops when the files sheet lists a different number. | `3` |

### `files`

One row per file. Each (period, part) is one resource of its dataset on DataSpace.

| Column | Required | What to write | Example |
| --- | --- | --- | --- |
| `dataset_key` | yes | The key of the dataset this file belongs to. _(format as Text)_ | `rainfall-district-annual` |
| `file` | yes | The file's path, relative to data_folder (batch sheet). | `rainfall/rainfall_2023.csv` |
| `period` | yes | The period the data in this file describes, as the source labels it, written in the canonical form: 2024 (a year), FY2023-24 (a financial year), 2024-Q1, FY2024-25-Q1, 2024-01 (a month) or 2024-01-15 (a day). For a one-off snapshot, the year (or date) the data is about. Never today's date or the upload date. _(format as Text)_ | `2023` |
| `part` |  | Only when a dataset has several files for one period (one per state, say): a short kebab-case name for this one, such as 'kerala'. _(format as Text)_ |  |
| `source_url` |  | The page this file came from. Blank: the dataset's source_website. |  |

### `columns`

One row per column of a dataset's tables. DataSpace shows the description beside each column, and the rows become the dataset's data dictionary. `cds-bulk columns` lists the columns it finds in the files, for you to describe.

| Column | Required | What to write | Example |
| --- | --- | --- | --- |
| `dataset_key` | yes | The key of the dataset whose files have this column. _(format as Text)_ | `rainfall-district-annual` |
| `name` | yes | The column exactly as DataSpace reads it: a CSV's header, a spreadsheet's first row on its first sheet, a JSON list's keys. | `rainfall_mm` |
| `description` |  | One plain sentence saying what the column holds, from the source's own glossary where it has one. When the source never explains it, write 'Not explained by the source.' | `Total rainfall recorded in the year.` |
| `type` |  | For the data dictionary (dropdown): text, integer, decimal, date, timestamp, boolean or geometry. _(dropdown)_ | `decimal` |
| `unit` |  | The unit as the source states it or the file labels it. Never inferred from the values. | `mm` |
| `allowed_values` |  | Only when the source fixes them: a range such as 0–100, or labels separated by ';'. |  |
| `key` |  | yes for the column(s) that together identify one row (district and year, say). _(dropdown)_ | `no` |
| `notes` |  | Anything else a user needs to know about the column. |  |
| `from` |  | Only when the source added the column later: the first period whose files have it. _(format as Text)_ |  |
| `until` |  | Only when the source dropped the column: the last period whose files have it. _(format as Text)_ |  |
<!-- columns:end -->
