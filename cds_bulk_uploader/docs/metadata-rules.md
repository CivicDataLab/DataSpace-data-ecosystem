# Metadata rules

Every dataset must meet these rules before it is uploaded to CivicDataSpace (DataSpace). They are
DataSpace-Scrapers' rules (`harness/rules/metadata-style.md`, which follows the data team's *CivicDataSpace:
Data uploading guidelines*, v2, October 2026), written for the workbook (2026-12-21). Edit the rules here first,
then bring `cds_bulk/rules.py` (what `check` enforces) and `docs/filling-the-sheet.md` (how to fill in the
workbook) in line.

The rules come first. **Methods**, at the end, gives the steps for finding each value in the files (periods,
places, column names, whether a file is real data), so that scripts can be made from them.

Each rule is marked with what enforces it:

- **✗ blocks:** `cds-bulk check` reports an error, and `upload` refuses the workbook.
- **! warns:** `check` reports a warning. The upload goes ahead, and the data team reads the warning when it
  reviews the draft.
- **review:** nothing checks it automatically; the person filling in the workbook and the data team do.

**Write for someone browsing DataSpace** who is deciding whether this is the data they need, not for the person
who prepared the files. Quote nothing you have not seen on the source, and never fill a gap with a guess: when
the source doesn't say, leave the optional cell blank.

## Where cds-bulk differs from DataSpace-Scrapers today

Settle each of these when editing the rules:

1. **Severity.** The scrapers block on every rule. cds-bulk blocks only on DataSpace's limits and CDL's policy,
   and only warns on the guidelines (the user's decision, 2026-12-14). The rules marked **! warns** below would
   block under the scrapers' rules.
2. **Description layout.** The scrapers write the details and caveats as lists under bold headings. cds-bulk
   writes paragraphs only, never a list (the user's decision, 2026-12-21).
3. **Column meanings.** When the source never defines a column, the scrapers infer its meaning from the files
   and record the evidence in `inferred_from`, for the data team to check. The workbook has no such column:
   cds-bulk takes only meanings the source or the files make plain, and otherwise writes
   `Not explained by the source.`
4. **Collections** (batches of documents with manifests) are a scrapers' idea that the workbook doesn't have;
   their rules are left out here.
5. **Geographies for data on several states.** The scrapers list every state and union territory. For the HMIS
   batch the user chose `India` (2026-12-21), which is also nic-metadata-cleaning's rule
   (`docs/metadata-derivation-methods.md`, section 5): several states make `India`, and the states are never
   listed.
6. **Abbreviations in titles.** The scrapers spell them out (`Consumer Price Index`, not `CPI`). For the HMIS
   batch the user asked for titles that start "HMIS health indicators …" (2026-12-21), naming the system the
   way people know it.

## Title

What it measures, where, and how often: `Daily rainfall by district, Bihar`,
`Consumer Price Index, All India (monthly)`. For a dataset that will not be updated (`frequency` = `not updated`),
say which years too: `District-wise daily rainfall in Bihar (2000–2020)`.

| Rule | Enforced |
| --- | --- |
| Its own title: no two datasets in the workbook share one (case and spacing aside) | ✗ blocks |
| No title CivicDataLab's organisation already has on DataSpace, whoever made it | ✗ the upload holds the dataset back |
| 300 characters or fewer (DataSpace's limit) | ✗ blocks |
| 60 characters or fewer | ! warns |
| No full stop at the end | ! warns |
| No special characters except brackets and dashes (an en dash `–` for ranges) | ! warns |
| No year in the title of a dataset that keeps updating: the title would go out of date, and the description shows the period | ! warns |
| Sentence case (names keep their capitals) | review |
| Abbreviations spelt out (`Consumer Price Index`, not `CPI`); put the abbreviation in the tags | review |
| The publisher's own name for the measure | review |

## Description

You don't write DataSpace's description. `cds-bulk` writes it from the `summary`, `method` and `caveats` you
write, and the details (below), as paragraphs of sentences, never a list:

> Daily rainfall in millimetres for each district of Bihar, compiled by IMD from its station records to
> support flood-risk and crop planning.
>
> Coverage: Bihar; smallest unit: district; districts: Patna, Gaya, Muzaffarpur. Period: from 2000, updated
> every year. Time step: daily. Source: [India Meteorological Department, Ministry of Earth
> Sciences](https://mausam.imd.gov.in/patna/rainfall).
>
> **Before you use it:** Days with no station report are blank, not zero.

| Rule | Enforced |
| --- | --- |
| The whole description fits DataSpace's 1,000 characters, formatting included (`check` says by how much it is over; `preview` shows it) | ✗ blocks |

### summary

One to three sentences: **what the data contains and why it was compiled**. Say what is counted or measured, of
what, and broken down how, in the words a person would search for. Say why it was compiled only when the source
says (UDISE+ collects school data "to plan school education").

| Rule | Enforced |
| --- | --- |
| Filled in | ✗ blocks |
| 50 to 400 characters | ! warns |

### method

Only when the data was changed beyond its file format: renamed columns, converted units, joined or reshaped
tables. Say what was changed and how. Not for downloading files or converting their format.

| Rule | Enforced |
| --- | --- |
| 400 characters or fewer | ! warns |

### caveats

Only what would **mislead someone who didn't know it**: a break in the series, missing periods or places,
provisional or revised figures, parts that don't add up to the total, zeros or blanks where numbers belong, a
changed definition. Each is a plain statement of what you saw in the files or read on the source, never a guess
at the reason. One per line in the cell (Alt+Enter); leave the cell blank when there are none.

| Rule | Enforced |
| --- | --- |
| At most five | ! warns |
| Each one sentence of 200 characters or fewer | ! warns |

### Never in the summary, method or caveats

All **review**:

- **Column names, field codes and abbreviations from the files** (`totTchSec`, `LGD code columns`). Describe
  the thing in words; the columns sheet describes the columns.
- **How the data was fetched:** APIs, dashboards, JSON, scraping.
- **File trivia:** how empty cells are written, encodings, file names, row counts.
- **Guesses:** "appears to", "seems to", "probably".
- **What DataSpace already shows:** the licence, the source link, sectors, geographies, the period, the list of
  files.
- Saying the same thing twice; marketing ("comprehensive", "valuable"); "this dataset provides".

### The details

Each detail has its own column, so it can move into a proper DataSpace field when the platform adds one.

| Column | What to write | Enforced |
| --- | --- | --- |
| `publisher` | The organisation that produced the data, as it names itself: department and ministry, or the office. Not the website, and not CivicDataLab | ! warns when blank or over 200 characters |
| `smallest_unit` | The smallest place one row describes: `country`, `state`, `district`, `sub-district`, `block`, `gram panchayat`, `village`, `city`, `ward`, `constituency`, `station`, `facility`, or a grid with its size (`100 m grid`) | ! warns when blank or not one of these |
| `frequency` | How often the publisher adds new data: `daily`, `weekly`, `monthly`, `quarterly`, `annual`, `irregular`, or `not updated` for a finished series | ! warns when blank or not one of these |
| `coverage_start` | The first period the **source** has, written as a period: `2024`, `FY2023-24`, `2024-01` | ! warns when blank |
| `coverage_end` | Only when `frequency` is `not updated`: the last period | ! warns when missing then, or set otherwise |
| `time_step` | The time one row covers, when the files' periods don't say it (daily readings in yearly files): `daily` … `annual` | ! warns when not one of these |
| `districts` | District-level data only: the districts covered, since DataSpace offers no districts to choose yet | review |
| `languages` | Only when text values are in an Indian script: the languages, as the publisher labels them | ! warns when not English or a scheduled language |

## Tags

Three to eight, lowercase: the variables, topics or uses someone would search for (`rainfall`,
`flood inundation`, `crop loss`), and the acronyms people type (`cpi`, `udise`). Tags are narrower than sectors.

| Rule | Enforced |
| --- | --- |
| Three to eight | ✗ blocks |
| Each 50 characters or fewer | ✗ blocks |
| Lowercase | ! warns |
| Not a sector's name (`climate action` is a sector, not a tag) | ! warns |
| No tag given twice | ! warns |
| Spelt the way DataSpace already spells the same tag, so one idea isn't split across spellings (the `lists` sheet shows them; a plural, hyphen or space counts as the same tag) | ! warns |
| **A dataset that serves DOST** carries the tag `dost`, plus each Indian language it holds by name (`hindi`, `odia`), or `indian languages` when they don't all fit, and `parallel-corpus` when it is a potential parallel corpus. They count toward the eight | review |

## Sectors

One to three that the dataset clearly belongs to. When DataSpace exports metadata, each sector becomes an EU
data theme, so a loosely chosen sector travels into other catalogues. When none fits well, choose the closest
and tell the data team.

| Rule | Enforced |
| --- | --- |
| One to three | ✗ blocks |
| Named exactly as one of DataSpace's sectors (the `lists` sheet) | ✗ blocks |
| No sector named twice | ✗ blocks |
| Clearly belongs there | review |

## Geographies

The places that together cover all of the data, at the most specific level DataSpace offers: `India` for data
about India as a whole; for state-wise data, every state and union territory it covers (and `India` as well when
it has an all-India row). DataSpace offers no districts yet: choose the state(s), and name the districts under
`districts`.

| Rule | Enforced |
| --- | --- |
| At least one | ✗ blocks |
| Named exactly as DataSpace names them (the `lists` sheet) | ✗ blocks |
| The most specific level that covers all the data | review |

## Licence

Use the licence the source states, written the way DataSpace names it (the dropdown). The ones sources state
most often:

| The source states | `license` |
| --- | --- |
| Government Open Data License – India (all of data.gov.in) | `GOVERNMENT_OPEN_DATA_LICENSE` |
| Creative Commons Attribution 4.0 (CC BY 4.0) | `CC_BY_4_0_ATTRIBUTION` |
| Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0) | `CC_BY_SA_4_0_ATTRIBUTION_SHARE_ALIKE` |
| Creative Commons Attribution-NonCommercial 4.0 (CC BY-NC 4.0) | `CC_BY_NC_4_0` |
| Creative Commons Attribution-NoDerivatives 4.0 (CC BY-ND 4.0) | `CC_BY_ND_4_0` |
| Creative Commons Attribution-NonCommercial-ShareAlike 4.0 (CC BY-NC-SA 4.0) | `CC_BY_NC_SA_4_0` |
| Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 (CC BY-NC-ND 4.0) | `CC_BY_NC_ND_4_0` |
| Creative Commons Zero (CC0 1.0) | `CC0_1_0` |
| Public Domain Mark 1.0 | `CC_PDM_1_0` |
| Open Data Commons Attribution License (ODC-By) | `OPEN_DATA_COMMONS_BY_ATTRIBUTION` |
| Open Database License (ODbL) | `OPEN_DATABASE_LICENSE` |
| Open Data Commons Public Domain Dedication and License (PDDL) | `PDDL_1_0` |

Older and national versions follow the same pattern (`CC_BY_3_0_IGO`, `CC_BY_SA_2_0_UK`): match the version and
the country the source states exactly, never the nearest one.

| Rule | Enforced |
| --- | --- |
| Filled in | ✗ blocks |
| One DataSpace offers | ✗ blocks |
| The one the source states. Never guess, and never pick between statements that conflict: a source with no licence, or conflicting ones, needs the data team's decision before it is uploaded | review |

## Source Website and Date of Creation

| Rule | Enforced |
| --- | --- |
| `source_website` filled in, and a web address: the page a person would visit for this data, not a file link. The description's Source link points to it | ✗ blocks |
| `date_of_creation`, when filled, written `YYYY-MM-DD` | ✗ blocks |
| `date_of_creation` only when the source states when the dataset was created or first released; never today's date or the upload date | review |
| Never write `Source identifier`: the upload adds it | there is no column for it |

## resource_name

Each file's resource is named for what it holds, not its file name: `"<short title>, {period}"`, with `{part}`
too when files have parts: `"CPI by state, {period}"`, `"Rainfall, {part}, {period}"`. `{period}` prints as
DataSpace shows it (2023-24, January 2024). The upload adds the data dictionary as its own resource.

| Rule | Enforced |
| --- | --- |
| Contains `{period}` | ✗ blocks |
| No placeholder other than `{period}` and `{part}` | ✗ blocks |

## Columns

Every dataset whose files hold tables describes its columns. DataSpace shows each description beside its
column, and the upload adds a **data dictionary** (one CSV with a row per column) built from the same rows.

| Rule | Enforced |
| --- | --- |
| `name` exactly as the file's header has it, in any script (Hindi, Tamil …): never cleaned or transliterated | ! warns: a name the file doesn't have shows as a column not described |
| Every column in the files is described | ! warns |
| No described column is missing from every file | ! warns |
| Description and unit together are 1,000 characters or fewer | ✗ blocks |
| A `type` on each column: `text`, `integer`, `decimal`, `date`, `timestamp`, `boolean` or `geometry` | ! warns |
| `key` = `yes` on the column(s) that together identify a row (state and year; date and district code), at least one | ! warns |
| `from` no later than `until` | ✗ blocks |
| `description`: one plain sentence saying what the column holds, from the source's own glossary, data dictionary or labels where it has them. When neither the source nor the files make the meaning plain, `Not explained by the source.` | review |
| `unit` as the source states it, or as the file labels it (a header such as "Amount (Rs. lakh)"). Never infer a currency or a scale (lakh, crore, thousands) from the values | review |
| `allowed_values` only when the source fixes them, never just the values the files happen to hold | review |
| `notes`: anything else a user needs, such as why values are missing, or the source's own name for a renamed column | review |
| `from` / `until` only when the source added or dropped the column partway through | review |

## Methods: how each value is found

These are the steps for finding a dataset's metadata in its files, written so a script can follow them. They
are adapted from nic-metadata-cleaning's methods (its own account is `docs/metadata-derivation-methods.md`),
leaving out what belongs only to NIC's work: its database, its captcha downloads, its sector list, its gazetteer
and its header cleaning (2026-12-21).

Every method, and every script made from one, follows four principles:

- **The first step that gives an answer wins.** The steps are in order of trust: what the source states, then
  the file's contents, then the title or the file name.
- **Never guess.** When no step gives an answer, leave the cell blank and list it for a person.
- **Never change what a person wrote.** A script fills only blank cells and keeps a copy of the workbook as it
  was (`<name>.xlsx.bak`), as `scan` and `columns` do.
- **Say where each value came from.** A script writes a report beside the workbook, with a row for each value
  it filled: the cell, the value, the step that gave it (`source`, `file column`, `file headers`, `file name`,
  `title`, `publisher`) and the evidence (the column, the header, the words matched). The reviewer checks the
  values there before anything is uploaded.

Each step says what cds-bulk does with it today; **new** marks a step no script does yet.

### M1. Is the file real data?

Nothing is read from a file until it is known to be data, and not an error reply saved under the dataset's
name. In order, stopping at the first failure:

| Step | Test | Today |
| --- | --- | --- |
| 1 | The file exists and is not empty | `check` blocks |
| 2 | It is not an HTML page: its first bytes, after any spaces and byte-order mark, start `<!doctype html` or `<html` (case aside) | `check` blocks |
| 3 | It is not a JSON error reply: its first 512 bytes, after any spaces, start `{"message"` or `{"error"` | **new** |
| 4 | Its type, read from its first bytes, is the one its extension says, and one DataSpace accepts | `check` blocks |
| 5 | A table has at least one data row under its header. An empty table usually means the site sent an empty result | `check` blocks |
| 6 | A JSON file of exactly 262,144 bytes (256 KiB) is a cut-off download: download it again | **new** |
| 7 | Its size, against DataSpace's upload limit. A larger file is held for a person to upload on the website | `check` warns |

A file that holds no table (a PDF, a ZIP of documents) gets no column names, row count or period from its
contents; those come from its title and file name only.

### M2. Column names

Fills the columns sheet's `name`. Today `cds-bulk columns` does this, and `check` compares the sheet with the
files. Only the first row of a file is read:

1. **Excel** (`.xlsx`, `.xls`): the first sheet's first row. Some `.xls` downloads are really text or HTML; read
   them as what their first bytes say they are.
2. **JSON**, recognised by its content (the first byte that isn't a space is `[` or `{`), whatever its
   extension, since some JSON is saved as `.csv`: the keys of the first record. The records are a top-level
   list, a list under any key of a wrapper object (`{"hospitalList": [...]}`), or the object itself. Without
   this step, a one-line JSON file splits at its commas into thousands of "column names".
3. **CSV**, in UTF-8 with or without a byte-order mark. Read the first record with a CSV parser, so that a
   quoted name holding a comma or a line break stays whole. DataSpace can't read the columns of a file in any
   other encoding (UTF-16, latin-1, cp1252): `check` warns, and the file must be converted to UTF-8 before it
   is uploaded.

Names are kept exactly as the file has them, in any script. An empty name becomes `Unnamed: <n>` and a repeated
name `<name>.1`, because that is how DataSpace reads them.

**Title rows above the header (new).** Many government spreadsheets have a title row or a merged banner above
the real header. The first row then gives `Unnamed: 1, Unnamed: 2 …`, or the report's title. Flag a file when
half or more of its first row's names are empty (a proposed threshold: nic-metadata-cleaning fixed these by
hand). DataSpace can't read its columns until the rows above the header are removed.

**Grouping files into datasets (new).** To compare two files' columns, make a signature of each: lowercase the
names, delete punctuation, drop serial-number columns (`S.No.`, `Sl. No.`, `Sr No`) and sort what is left as a
set. Files with the same signature can be one dataset's periods. Small differences, such as a spelling, a serial
number or a year inside a name, don't make a new dataset; record them in the columns sheet with `from` and
`until`.

### M3. Row count

Not a DataSpace field. It shows files that are empty or cut off. A row is a data row after one header row;
blank rows don't count. Today `check` only tests that a table has a data row; counting is **new**.

| File | How rows are counted |
| --- | --- |
| CSV | Records, counted with a CSV parser, so a quoted value with a line break counts once. When one record runs over an unreasonable number of lines (an unbalanced quote swallows the rows after it), count physical lines instead, and say so in the report |
| Excel | The rows of the first sheet that isn't empty, read with calamine |
| JSON | The length of the top-level list, or of its `records` or `data` list |
| PDF, ZIP of documents | None |

Counting lines (`wc -l`) gives too many when values hold line breaks. A person looks at every file with 0 to 5
rows.

### M4. File size

The file's size in bytes, from the file system. Today `check` compares it with DataSpace's upload limit, and
`preview` shows it.

### M5. Period and coverage

Fills each file's `period` (files sheet), and the dataset's `coverage_start` and `coverage_end`, written as
periods: `2024`, `FY2023-24`, `2024-Q1`, `2024-01`, `2024-01-15`. Today `scan` reads a file's period from its
name when the name holds exactly one (`cds_toolkit/periods.py`); reading the contents is **new**.

**In order of trust:**

1. What the source states (its catalogue entry, its page), when it is right.
2. The file's contents (below).
3. The file name or the title.
4. Nothing found: blank, never a guess.

**From the file's contents:**

1. **Drop total rows:** rows where any cell says `total`, `sum` or `average`. If that drops every row, keep them
   all.
2. **Find a date column.** For each column, look at up to 2,000 values, and work out the share that hold a year
   from 1800 to 2035. The column with the highest share is the date column only if both hold:
   - more than half of its values hold a year;
   - its name names a time: year, yr, date, month, period, quarter, FY, financial year, as on, as at, time, week
     or day.

   A name that carries its own year (`No. of Registrations - 2016-17`) is a measure for that year, not a date
   column. Columns about a person (`date_of_birth`, `year_of_birth`, `year_of_marriage`) are never the date
   column. The period runs from the earliest start to the latest end of the column's values: read them all
   where the file allows, and at least 5,000.
3. **Otherwise, the column names.** A wide table with a column per period (`2015-16, 2016-17, 2017-18`) covers
   the first to the last.
4. **Otherwise, the title or the file name.**

**Reading a date:**

| The text says | Start | End |
| --- | --- | --- |
| A day: `2015-07-24`, `24-05-2017`, `08.11.2021`, `26-Sep-2013` | that day | that day |
| A month: `May 2019`, `Nov.2018` | its first day | its last day |
| A fiscal year: `2020-21` | 1 April 2020 | 31 March 2021 |
| A range: `2014-18`, `2005-2009` | see below | see below |
| A plain year: `2011`, `during 2010` | 1 January | 31 December of the same year |
| `from 2005`, `since 2005` | 1 January 2005 | blank: never invent an end |
| A month inside a fiscal year: `January 2019-20` | the month in the calendar year it falls in (January 2020) | its end |
| `upto <month>` in a fiscal year | 1 April of that fiscal year | the end of that month (a running total) |
| `for <month>` | that month | that month |
| A two-digit end year | | with its century: `2015-16` ends in 2016, `1999-00` in 2000 |

A cell with several dates ("A to B") covers the earliest start to the latest end.

**A range is not always a fiscal year.** Money, budget and plan data run April to March, and so do files with
fiscal-year columns or "as on 31 March". A census series, or a "2005-2009" series of calendar years, runs
January to December. Check the file for every range that isn't about money.

**What is not the period:**

- Numbers that look like years: 1809 registrations, "15-1800hrs", the year of an Act, a commissioning year.
  This is why a date column needs a time word in its name.
- "Population (2011)", census reference years and price-index base years (`2011-12=100`): they describe the
  measure.
- The date the data was uploaded, or an "as on" date of the release. Mission Antyodaya 2020 was once dated 2023,
  its upload year.
- Future end dates of ongoing projects, and projections: a person decides.

When the file and the title disagree badly, the title usually wins.

**Checks (new):**

- Each file's `period` lies between the dataset's `coverage_start` and `coverage_end`. This needs only the
  workbook.
- Each file's `period`, and the dataset's coverage, agree with the years found in the file: in its column
  names, in its date, year or period columns, and in full dates anywhere in it. Anything but `ok` is a warning:

  | Verdict | Meaning |
  | --- | --- |
  | `ok` | They agree, allowing a year's slack for fiscal years |
  | `wider` | The stated period runs 2 or more years beyond the file's years, at either end |
  | `outside` | The file's years fall 2 or more years outside the stated period |
  | `disjoint` | They don't overlap at all |
  | `no years`, `unreadable` | There is nothing to compare |

  Measure a span as `(end − start).days / 365.25` years, not `end_year − start_year + 1`, which counts a fiscal
  year as two.

### M6. Geographies, smallest unit and districts

Fills `geographies`, `smallest_unit` and `districts`. Places are matched with DataSpace's own list
(`dataspace/reference.json`, the workbook's `lists` sheet) and written as DataSpace spells them. Today `check`
blocks a geography DataSpace doesn't have; finding places in the files is **new**.

**From the file:**

1. Read up to 5,000 rows.
2. Find the place columns by their names, the most specific kind first:

   | Kind | The name holds |
   | --- | --- |
   | sub-district | sub-district, sub-division, tehsil, tahsil, taluk, mandal, block, circle, panchayat samiti |
   | district | district, distt, dist, zila, zilla, jila |
   | state | state, states, State/UT, state_ut, rajya |

   Skip a name that only qualifies a place: code, id, no., number, count, rank, share, %, population, area,
   amount, expenditure, scheme, headquarters, distance, within, outside, nearest, highway, km.
3. Collect each place column's distinct values, up to 400. A wide table with a column per state gives its
   states from its column names. A value `India` or `All India` means the data covers the country.
4. Match the states with DataSpace's names, ignoring case and `And`/`and` (`Dadra And Nagar Haveli`). A state
   DataSpace doesn't list, or that matches two of its names, is for a person.

**From the title:** state names, and the pattern `<District> of <State>`.

**Deciding:**

| Found | `geographies` | `districts` |
| --- | --- | --- |
| `India` or `All India`, in the file or the title | `India` | |
| More than one state | `India` (difference 5, above) | |
| One state, with no district, or with every district of it | the state | |
| One state and one district (or one sub-district in it) | the state | the district |
| A place, but no state for it | blank: a person decides | |
| No place at all | blank: a person decides | |

`smallest_unit` is the kind of the most specific place column (`sub-district`, `district`, `state`), or
`country` when the file has none and the data covers the country.

**Fallbacks**, only when nothing above gives an answer, and marked for review in the report:

1. The publisher is a state's department: that state.
2. The title names exactly one state: that state.
3. The title says India or All India: `India`.
4. A central publisher with no state department (Rajya Sabha, NCRB, NITI Aayog) suggests `India`; a person
   confirms it.

**Places that moved:** a district goes under the state it is in today: Telangana's districts (in Andhra Pradesh
until 2014), and Leh and Kargil (in Jammu and Kashmir until 2019, now Ladakh).

**Pitfalls:**

- `India` says the data covers the country. Write it only on evidence, or for several states (difference 5).
- Some district names exist in more than one state (Aurangabad, Bilaspur, Hamirpur). Never take a district's
  state from its name alone: take it from the same row, the title, or a person.
- A district spelled like its state never replaces the state.

### M7. Sector

Fills `sector_1` to `sector_3`. Judged from the metadata, not the file: the title, the publisher, the source's
own sector or category, its notes, the frequency and the smallest unit. Today `check` blocks a sector DataSpace
doesn't have; proposing sectors is **new**.

Proposed rules, not yet agreed (nic-metadata-cleaning hasn't agreed them either):

1. Choose by what the data measures, not by who publishes it: Rajya Sabha's answers about health go under
   health.
2. More than one sector only when the dataset really covers two areas.
3. DataSpace's names exactly. When none fits well, the closest, and tell the data team. The HMIS batch is under
   Urban Development because production has no health sector.

A script may propose sectors, by rules or with a language model; a person confirms them.

### M8. Source website

Fills `source_website` (for the batch, or per dataset) and a file's `source_url`. **The user supplies it; it is
never derived or guessed.**

- It is the original source system, such as the ministry's own MIS or portal, and not data.gov.in's page for
  the dataset.
- Record it at the level the user gives it: the whole batch, or one dataset.

A script may propose candidates for the user to confirm (**new**, not built):

- data.gov.in's `domain` field, which says which data.gov.in site holds the dataset (`tn.data.gov.in`,
  `smartcities.data.gov.in`);
- the `datafile_url` of a resource served by an API, which points at the source system;
- notes and descriptions that name the source portal.

### M9. Order of work for a new batch

1. Keep the files as they were received: scripts read them and never change them. The upload stages copies.
2. Check that each file is real data (M1), and download again whatever fails.
3. Read the column names (`cds-bulk columns`, M2), and group files with the same columns into datasets.
4. Count the rows (M3), and look at every file with 0 to 5.
5. Find the periods: each file's (`cds-bulk scan` from file names, then M5), then each dataset's coverage.
   Check every range that isn't about money against its file, keep a plain year to that year, and compare the
   stated periods with the files.
6. Find the geographies, the smallest unit and the districts (M6).
7. Choose the sectors (M7).
8. Ask the user for the source website (M8).
9. Run `cds-bulk check` and `cds-bulk preview`, and read the report of every value a script filled.

## Checking your work

```sh
uv run cds-bulk check batches/my-batch.xlsx     # every ✗ and ! rule, at its cell
uv run cds-bulk preview batches/my-batch.xlsx   # the description, the columns and the files, as DataSpace will show them
```
