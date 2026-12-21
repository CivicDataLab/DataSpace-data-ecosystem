# How metadata fields are derived from the datasets

This document explains how each of these metadata fields is filled from the dataset files and the portal metadata:
- temporal coverage
- spatial coverage
- headers (Conforms To)
- row count
- file size (Extent)
- sector
- source website

Each section has the same parts:
- **Where it is stored:** columns and value format, per lot.
- **Input:** what the method reads.
- **Method:** the steps in order. The first step that gives an answer wins.
- **Script:** the script and the command to run it.
- **Rules:** conventions every value follows.
- **Pitfalls:** mistakes we made and fixed, so they are not repeated.
- **How to check:** how to verify the result.

Lots and tables used throughout:

| Lot | Dublin Core table | DCAT table | Raw table (never edited) |
|---|---|---|---|
| Lot 1 | `dublin_core_metadata` | `dcat_metadata` (view) | `raw_metadata` |
| Lot 2 | `dublin_core_remaining` | `dcat_remaining` (view) | `remaining-raw-datasets` |
| Lot 3 | `dublin_core_lot3` | `dcat_lot3` | `lot3_raw` |
| All lots | `dublin_core_all_lots` | `dcat_all_lots` | n/a |

The database is DuckDB: `transformation/metadata.db`.
- Run Python as `PYTHONPATH=venv/lib/python3.12/site-packages python3 ...`.
- Only one process may write to the database at a time.
- Values are written to the new side only (the lot tables and the all-lots tables). Raw tables keep what NIC sent.
- Re-export the all-lots tables after the lot tables change.

---

## 0. Before anything: get the dataset files

Every field below except sector and source comes, at least partly, from the downloaded file. So the file must be downloaded first.

**Where the files are**

| Folder | File name | Holds |
|---|---|---|
| `data/final_batch_downloads` | `<uuid>.<ext>` | Lot 2 |
| `data/lot3_downloads` | `<uuid>.<ext>` | Lot 3. Only part is on this machine; the rest is on the EC2 machine. |
| `data/first_batch_downloads`, `data/first_batch_datasets`, `data/sample_downloaded_files` | `<uuid>.<ext>` | Lot 1 and early samples |
| `data/aikosh_downloads` | `<nid>.<ext>` | AIKosh. This is the only folder named by nid. |

When a script looks for a dataset's file, it searches these folders in the order above and uses the first match. `data/final_batch_downloads` is the only folder that matches Lot 2 one-to-one.

**Downloading**
- Script: `scripts/dataset-download.py`, with shared helpers in `scripts/download_core.py`.
- The download is a three-step exchange with data.gov.in:
  1. Get a captcha token. The script solves the captcha image with OCR (`scripts/captcha.py`).
  2. Exchange the token for a JWT.
  3. Download the file with the JWT. The file's real type is detected from its first bytes, not from the declared format.
- The input needs these fields per dataset: `nid`, `uuid`, `file_format` (Dublin `Format`), and `field_resource_type` (Dublin `Accrual Method`).
- By default the script reads `dublin_core_lot3`. For Lot 2, pass all of these:
  `--metadata-path <csv> --downloads-folder data/final_batch_downloads --log-path <new log> --no-db-flag`
- Every attempt is written to the log.
  - A logged success, or a file now on disk, counts as downloaded.
  - Datasets that fail stay in `data/undownloadable_datasets_all_lots.csv`. Their `merge_method` is `Uncategorized`.

**What to check before deriving anything**
- The file is not an error page saved under the dataset's name. A file that starts with `<html`, or is a few hundred bytes of JSON error text, is not data. `detect_error_body` in `dataset-download.py` catches these.
- The file is a table. PDFs, KML files, APKs and images get no headers, row count or period from the file. Those come from the title only.
- **Machine-specific paths:** several older scripts still hard-code `/home/aakash/NIC/Newfolder/...` for `DB_PATH` or the data folder. Change these before running on another machine. Affected scripts:
  - `Temporal_script.py`
  - `count_rows.py`
  - `fill_extent_from_disk.py`
  - `add_header_count.py`
  - `curate_collection_row_count.py`
  - `Temporal_script_aikosh.py`

  `fill_headers_remaining.py` points at this machine's `/media/...` path.

---

## 1. Headers (`Conforms To`)

**Where it is stored**

| Column | Holds |
|---|---|
| Dublin `Conforms To` / DCAT `dcterms:conformsTo` | The cleaned column headers, joined by `,` with no spaces |
| `headers_cleaned` | TRUE if any header had characters removed |
| `header_count` | Number of non-blank headers |

All three are on every lot's tables. For example: `State,District,Market,Commodity,Variety,Grade,Arrival_Date,Min Price,Max Price,Modal Price` has `header_count` 10.

**Input:** the downloaded file. Only its first row is read.

**Method:** `get_headers()` in `transformation/fill_headers_remaining.py`.
1. **PDF.** If the file starts with `%PDF-`, it has no headers. Record it as a failure; do not write `%PDF1.4` as a header.
2. **Excel** (`.xls`, `.xlsx`). Read with `pd.read_excel(path, nrows=0)`, which gives the first sheet's first row. Some `.xls` downloads are plain text; if Excel parsing fails, read the file as CSV.
3. **JSON.** Detected by content: the first non-space byte is `[` or `{`, whatever the extension, because some JSON is saved as `.csv`. The headers are the keys of the first record. The records are found in one of three places:
   - a top-level array;
   - an array under any key of a wrapper object (`{"hospitalList": [...]}`);
   - the object itself.

   Without this step, a one-line JSON file splits on its commas into thousands of "headers".
4. **CSV.**
   - Encoding: try UTF-16 when the file starts with a UTF-16 byte-order mark, then UTF-8, latin-1 and cp1252.
   - Delimiter: tab if the first line has more tabs than commas, otherwise comma.
   - Read the first record with the `csv` module, so quoted headers that contain commas or line breaks stay whole.

Clean each header by deleting every character outside `[a-zA-Z0-9_%. /]`. Set `headers_cleaned` to TRUE if anything was deleted.

`header_count` is the number of headers that are not blank after cleaning. If every header is blank, record a failure instead of writing an empty string. An empty string would look "pending" and be rewritten on every run.

**Script**
- `transformation/fill_headers_remaining.py` (Lot 2). It is resumable: it only fills rows whose `Conforms To` is still blank, and it logs unreadable files to a CSV.
- `transformation/utils/fill_headers_aikosh.py` (AIKosh).
- `transformation/utils/add_header_count.py --table <t>` recomputes `header_count` from `Conforms To`.

**Rules**
- The header row is assumed to be the first row of the file.
- Headers are kept in file order. When comparing two datasets for merging, use `header_signature()` in `transformation/utils/dataset_headers.py`. It lowercases headers, strips punctuation, drops serial-number columns, and sorts them as a set.
- Header variants that can be reconciled still belong to the same collection. Examples: spelling differences, `S.No.`, and fiscal-year tokens. See `transformation/utils/header_reconcile.py`.

**Pitfalls**
- **Title rows above the header.** Many government Excel files have a title row or merged banner above the real header. The first row then gives "Unnamed: 1, Unnamed: 2…" or the report title. Forty-four of these were fixed by hand with `transformation/utils/fix_malformed_headers.py`. About 140 similar rows are still unfixed.
- **Non-Latin text is lost.** The cleaning removes all non-Latin characters, so a Hindi or Tamil header becomes blank or partial.
- **Very long cells.** Very wide files can exceed Excel's 32,767-character cell limit. The export cuts the cell; the database keeps the whole value.

**How to check:** `header_count` should equal the number of comma-separated parts of `Conforms To`. Open a sample of files with `headers_cleaned = TRUE` or with "Unnamed" in `Conforms To`.

---

## 2. Row count

**Where it is stored**

| Lot | Where |
|---|---|
| Lot 1 | `dublin_core_metadata.row_count`: 206,895 of 206,972 rows filled |
| Lots 2 and 3 | The `row_count` column is filled only for the datasets recovered on 30 Nov 2026 (Lot 2: 129, Lot 3: 23) |

For everything else, the counts are in cache files:
- `data/row_count_cache_final_batch_downloads.csv` (Lot 2)
- `data/row_count_cache_lot3_downloads.csv` (Lot 3)

Each cache has these columns: `name, size, mtime_ns, row_count, kind, note`.

**Input:** the downloaded file.

**Method:** use the rules in `transformation/utils/merge_method_row_counts.py`. They are more accurate than Lot 1's older method. Row count means **data rows after a single header row, with blank rows ignored.**

| File type | How rows are counted |
|---|---|
| CSV / delimited text | Records counted with the `csv` module, so a quoted value with a line break counts once. If one record spans an unreasonable number of lines (an unbalanced quote swallowing the rows after it), the physical line count is used instead and a note is written. |
| Excel | The first non-empty sheet, read with calamine. An `.xls` that is really HTML or text is counted as that. The type is detected from the file's first bytes. |
| JSON | The length of the top-level list, or of the `records` or `data` array |
| HTML table | Number of `<tr>` minus 1 |
| PDF, KML, APK, images | No count; a note is written |

**Script**
```
python3 transformation/utils/merge_method_row_counts.py count  --lot 2 --workers 6
python3 transformation/utils/merge_method_row_counts.py export --lot all
```
- The cache is keyed by file name, size and modification time, so a rerun only opens new or changed files. The Lot 2 drive is slow.
- Lot 3 was counted on the EC2 machine and brought in with the `import` sub-command.

The Lot 1 column came from `transformation/count_rows.py`, which counts `wc -l` minus 1 per CSV. A file that exists but times out is left unchanged, not set to NULL.

**Pitfalls**
- `wc -l` counts physical lines, so quoted line breaks make Lot 1's counts slightly too high on some files.
- A 0 row count on a downloaded file means the site sent an empty list. Those datasets are `Uncategorized`, not `non-mergeable`.
- A JSON file of exactly 256 KiB is a truncated download. Re-download it; do not count it.

**How to check:** open a few files with very low counts (0–5) and compare them by eye. `dataset-download.py --retry-low-rows` re-downloads datasets below a row threshold.

---

## 3. File size (`Extent`)

**Where it is stored:** Dublin `Extent` / DCAT `dcat:byteSize`, in bytes.

**Method:** `os.stat()` of the downloaded file. Where there is no file on disk, the size the portal API reported (`file_size` in the raw table) is kept rather than blanked.

**Script:** `transformation/fill_extent_from_disk.py`.
- It only writes rows where the stored value differs from the size on disk.
- `--fix-file-present` also sets `file_present`.

---

## 4. Temporal coverage

**Where it is stored**

| Lot | Column | Format |
|---|---|---|
| Lot 1 | `Temporal Coverage` | `start:2018-04-01;end:2019-03-31` |
| Lots 2 and 3 | `data_time_period_from` / `data_time_period_to` | `2013-07-24T00:00:00` / `2013-07-24T23:59:59` |
| Lots 2 and 3 | `Temporal Coverage` | `2013-07-24/2013-07-24` |
| DCAT, all lots | `dcterms:temporal` | `dcat:startDate: 2013-07-24; dcat:endDate: 2013-07-24` |
| Lot 3 only | `temporal_source`, `temporal_check` | How each value was found, and whether it was corrected or filled |

**Input, in order of trust**
1. The dates NIC sent (Lots 2 and 3 raw `data_time_period_from/to`). These are kept when they are right.
2. The data file.
3. The title.

### 4.1 Method for one dataset

`analyze_dataset()` in `transformation/temporal/Temporal_script.py`:

1. **Drop total rows.** Remove rows where any cell says `total`, `sum` or `average`. If every row is removed this way, use the original rows.
2. **Find a date column.** For each column, check up to 2,000 values and work out the share that contains a year between 1800 and 2035. Take the column with the highest share. It counts as the date column only if both of these hold:
   - more than 50% of its values hold a year; and
   - its **header names a time field**: year, yr, date, month, period, quarter, FY, financial year, as on, as at, time, week or day. A header that carries its own year (for example `No. of Registrations - 2016-17`) is a measure for that year, not a date column.

   If a column qualifies, read up to 5,000 values. The period runs from the earliest start to the latest end.
3. **Otherwise, use the column headers.** Parse every header as a date. This covers wide tables such as `2015-16, 2016-17, 2017-18`. The period runs from the earliest to the latest.
4. **Otherwise, use the title.** Parse it with the same date parser.
5. If nothing is found, leave the period blank. Never guess.

Lot 3's `temporal_source` labels record which of these steps gave the value:

| `temporal_source` | Lot 3 rows |
|---|---|
| `content_column` (step 2) | 6,148 |
| `content_headers` (step 3) | 8,486 |
| `title` (step 4) | 14,037 |
| `original_unverified` (NIC's value kept, no file evidence) | 137 |
| `manual` | 3 |
| `none` | 787 |

Lot 3 was processed on the EC2 machine; that run's script is not in this repository.

### 4.2 Date rules

The same rules apply in every script: `extract_date_interval()` in `Temporal_script.py`, `transformation/utils/extract_coverage_from_title.py`, and `transformation/temporal/temporal_coverage_metadata.py`.

| What the text says | Start | End |
|---|---|---|
| Full date `2015-07-24`, `24-05-2017`, `08.11.2021`, `26-Sep-2013` | that day | that day |
| Month and year `May 2019`, `Nov.2018` | first day of the month | last day of the month |
| Fiscal year `2020-21` | 1 Apr 2020 | 31 Mar 2021 |
| Range `2014-18` / `2005-2009` (see the warning below) | 1 Apr of the first year | 31 Mar of the last year |
| Plain year `2011`, `during 2010` | 1 Jan | 31 Dec of **the same** year |
| `from 2005` / `since 2005` | 1 Jan 2005 | blank. Never invent an end. |
| A month inside a fiscal year (`January 2019-20`) | the calendar year that month falls in (January 2020) | |
| `upto <month>` in a fiscal year | 1 Apr of that fiscal year | end of the month (cumulative) |
| `for <month>` | that month only | |
| Two-digit end year | rebuilt with the century: `2015-16` → 2016, `1999-00` → 2000 | |

A cell can hold several dates (for example "A to B"). The period is then the earliest start to the latest end.

**Warning: ranges are always written as fiscal years.** The scripts treat every `YYYY-YY` or `YYYY-YYYY` range as April–March. That is right for money, budget and plan data, but not always for other data: a census series or a "2005-2009" calendar series runs January–December.

In the 15 Dec 2026 sweep (`scripts/fix_temporal_other_errors_20261215.py`), such ranges were changed to January–December only where the data file confirmed calendar years. Rows with fiscal-year columns or "as on 31 March" stayed April–March.

A new run brings the April–March value back, so check the file for every range that is not about money (section 4.5).

### 4.3 Lot-specific steps

**Lot 1 (HMIS and Annual Health Survey)**
- `transformation/temporal/temporal_coverage_metadata.py` derives the period from the title. This covers 99.3% of the table. It is staged first, with the pattern that matched; `--apply` writes it.
- For titles with no date, `transformation/temporal/temporal_coverage_from_files.py` reads the file:
  - The header row first.
  - Otherwise, DuckDB min/max over the time-like columns. DuckDB streams the file, so the 130–270 MB AHS files fit in memory.
- Columns about a person, such as `date_of_birth`, `year_of_birth` and `year_of_marriage`, are excluded.
- AHS survey rounds are dated from the published fieldwork windows:
  - baseline: Jul 2010 – Mar 2011
  - first update: Oct 2011 – Apr 2012
  - second update: Nov 2012 – May 2013

**Lot 2**
- NIC's own dates are kept where present.
- Blank rows with a file on disk were dated with `Temporal_script.py`. The remaining blanks were dated from the title with `extract_coverage_from_title.py --all`.
- Final values live **only** in `dublin_core_remaining` and the all-lots tables.
- **Do not** re-run `Temporal_script.py` or `extract_coverage_from_title.py` against `remaining-raw-datasets`. Since 19 Nov 2026 that table holds NIC's raw dates again.

**AIKosh:** `transformation/temporal/Temporal_script_aikosh.py`. It uses the same logic and writes to a CSV.

### 4.4 Pitfalls

Each of these was found in real data and fixed:
- **Counts read as years.** "No. of Registrations" values of 1809, "15-1800hrs", Act years and commissioning years were all read as periods (1800–1899, 0200, 3021). That is why the time-word header rule exists. When the file and the title disagree badly, the title usually wins. The exception is "in reply to Question on" titles, where the file's own range can be real.
- **The calendar-year +1 overshoot.** NIC stored "during 2003" as 1 Jan 2003 – 31 Dec **2004**. The rule is that a plain calendar-year title covers that year only. This was trimmed on 45,557 Lot 2 rows after a file sample confirmed it. "Act, YYYY" titles are excluded.
- **Fiscal year vs calendar year.** Money, budget and plan titles are fiscal (Apr–Mar). City titles of the form "Topic : City : YYYY-YYYY" are usually fiscal years too. Census and population titles are calendar years. **Check the file before applying a title rule to many rows.**
- **Headings that are not the period.** "Population (2011)", census reference years and price-index base years (`2011-12=100`) describe the measure, not the period covered.
- **Upload or as-on dates.** These are not data periods. Example: Mission Antyodaya 2020 was stored as its 2023 upload date.
- **Projections and completion dates.** Ongoing projects can have future end dates; these need review, not automatic trimming.
- **A bare year read as a full date.** It must be handled as a full year. Code that computes a span should use `(end - start).days / 365.25`, not `end_year - start_year + 1`; the latter counts a fiscal year as two years.

### 4.5 How to check

`scripts/temporal_file_check.py` compares the stored period with the years found in the file:
- the column headings;
- values in date, year or period columns;
- full dates anywhere in the file.

```
python3 scripts/temporal_file_check.py sample --per 5 --out data/temporal_file_sample_<date>.csv
python3 scripts/temporal_file_check.py scan --ministry "<publisher text>" --out data/temporal_scan_<date>.csv
```

Verdicts:
- `ok`: one year of slack is allowed for fiscal years.
- `wider`: the stored period runs 2+ years beyond the file at either end.
- `outside`: the file's years fall 2+ years outside the stored period.
- `disjoint`: no overlap at all.
- `no years`, `no file`, `unreadable`.

Rule: take a random sample per ministry. Scan the whole ministry only when its sample shows errors.

---

## 5. Spatial coverage

**Where it is stored**

| Column | Holds |
|---|---|
| Dublin `Spatial Coverage` / DCAT `dcterms:spatial` | The geography as a string. This always ends in `India`. |
| `spatial_coverage` (Lots 2 and 3) | Same value as `Spatial Coverage` |
| `spatial_states`, `spatial_districts`, `spatial_subdistricts` | Every place found, joined by `; ` |
| `spatial_level` | `national`, `multi_state`, `state`, `district` or `sub_district` |
| `spatial_source` | Where the evidence came from: `title`, `content`, `both`, `publisher`, `catalog_title` or `none` |

How the coverage string is written:

| Level | Coverage string |
|---|---|
| national, or several States | `India` |
| one State | `Bihar, India` |
| one district | `Nalanda, Bihar, India` |
| one sub-district | `Rajgir, Nalanda, Bihar, India` |

A list of several States is **never** written into the coverage string. The token before "India" is read as *the* State, so a multi-State dataset gets `India` and its States go in `spatial_states`.

### 5.1 Method

Script: `transformation/temporal/Spatial_script.py`. It runs in two phases.

**Phase 1, `--extract`.** This scans each file and caches the results in `data/spatial_extract_cache.jsonl`.

1. Read up to 5,000 rows. Excel files over 60 MB are skipped and recorded.
2. Classify the column headers. The most specific type is checked first:

   | Header type | Matches |
   |---|---|
   | sub-district | sub-district, sub-division, tehsil, tahsil, taluk, mandal, block, circle, panchayat samiti |
   | district | district, distt, dist, zila, zilla, jila |
   | State | state, states, State/UT, state_ut, rajya |

   Headers that only qualify a place are ignored: code, id, no., number, count, rank, share, %, population, area, amount, expenditure, scheme, headquarters, distance, within, outside, nearest, highway, km.
3. Collect up to 400 distinct values per geography column. A wide file with one column per State contributes its headers. An "All India" value is evidence of national scope.
4. Record each (sub-district → district → State) triple seen on a row.

**Phase 2, `--resolve`.** This builds a gazetteer from all the files and resolves each dataset.

1. **Gazetteer.** Build district → State and sub-district → district from the triples of **every** file. A link is kept only when it is seen at least 3 times and one parent has at least 60% of the sightings. Ambiguous names such as Aurangabad, Bilaspur and Hamirpur therefore resolve to nothing instead of to a coin flip.
2. **Title evidence.** Match the closed State/UT list and the "<District> of <State>" patterns (`transformation/utils/title_components.py`). The title parser's junk (for example "Cotton Yarn" read as a district) is dropped because it is not in the gazetteer.
3. **Combine.** Combine the file evidence and the title evidence. A district-only or sub-district-only dataset gets its parents from the gazetteer.
4. **Decide the level.**
   - One State with one district and one sub-district → `sub_district`.
   - One State with one district → `district`.
   - One State with no district, or a district-wise file for the whole State → `state`.
   - More than one State → `multi_state` (`India`).
   - The file or title says India or All India → `national` (`India`).
   - A place was found but no State could be attached → `unresolved`, and the coverage is left blank.
   - No evidence → `unknown`, and the coverage is left blank.

**Fallbacks for blanks.** `transformation/utils/fill_spatial_from_publisher.py` fills what is still blank, most specific evidence first:
1. The publisher names a State followed by a city: `<city>, <State>, India`. These are mostly the Smart Cities Mission rows, which are city-level, not national.
2. The publisher names a State: `<State>, India`.
3. The catalog title names exactly one State: `<State>, India`.
4. The catalog title says India or All India: `India`.
5. Otherwise `India`. Every dataset still blank at this point is from a central publisher with no State department, such as Rajya Sabha, NCRB or NITI Aayog.

**Title correction.** `transformation/utils/fix_spatial_coverage_from_title.py` overrides the coverage in two cases:
- the coverage is `India` but the title is about one State; or
- the coverage names a different State from the title.

Districts that have since moved get today's State: Andhra Pradesh → Telangana, and Leh and Kargil → Ladakh. The script builds a change CSV first (`build`) and writes it with `apply`.

Lot 2 counts by `spatial_source`:

| Source | Rows |
|---|---|
| title | 36,319 |
| both | 30,207 |
| content | 26,199 |
| publisher | 21,890 |
| catalog_title | 2,956 |
| none | 150 |

**AIKosh:** `transformation/temporal/Spatial_script_aikosh.py` uses the same logic and writes to a CSV. Its gazetteer is still built from the full shared cache.

### 5.2 Pitfalls

- **The cache is partial.** It holds about 48,000 of the 111,000 Lot 2 files. `--resolve` overwrites five of the six spatial columns, so a run with no limit blanks the detail columns of every file not in the cache. Always scope it:
  ```
  python3 transformation/temporal/Spatial_script.py --resolve --only-uuids <file> --backup none
  ```
- **`India` means national scope.** Writing it is a positive claim (the HVD geo score gives it credit). The script itself never writes `India` without evidence; only the publisher fallback does, and it records that in `spatial_source`.
- **Spelling of the same place.** The State is written in its canonical spelling, last in the string. A district spelled like its State must not replace it (for example "Dadra And Nagar Haveli" vs "Dadra and Nagar Haveli").
- **Known issue, not fixed: Lot 1 HMIS district reports.** Some "Item-wise report for <District> of <State>" rows carry another district, or a duplicated name. For example:
  - Saran → "Bihar, Nalanda, Bihar, India"
  - Kulgam and Reasi → "Jammu, Jammu, Jammu And Kashmir, India"

  Many others give only the State, where the title names the district (Karnataka, Tripura, Jharkhand). A title-based fix like `fix_spatial_coverage_from_title.py`, extended to districts, would correct them.

**How to check:** compare `spatial_level` and the coverage string with the title on a sample per `spatial_source`. Rows with `unknown` or `unresolved` need a person to look at them.

---

## 6. Sector

**Where it is stored**

| Column | Holds |
|---|---|
| `Subject[sector_resource]` / DCAT `dcat:theme` | The **dataset's own** sector |
| `Subject[sector]` | The **catalog's** sector. It is the same on every dataset of a `new_catalog_title`, and equals the catalog table's `Subject[sector]`. |

Format, from the vocabulary: `Sector; Sub-sector` pairs joined by `, `. A bare `Sector` is allowed when no sub-sector fits. For example: `Agriculture; Agricultural Marketing, Health and Family welfare; Health`.

The raw portal value (`All`, `Statistics`, flat comma lists) stays in the raw tables only.

**Input:** this field is judged from the metadata, not from the file. The model sees:
- title
- catalog title
- ministry/department
- the portal's own sector
- note
- frequency
- govt type
- granularity

### 6.1 Method

1. **Dataset sector.** `transformation/llm_batch_classifier.py` sends each dataset to an LLM through the OpenAI Batch API (`MODEL` in the script). It returns `generated_theme`, which must use only `SECTOR_VOCAB` (listed in the script's prompt).

   How the theme reaches the table:
   - **The first time**, the fill scripts wrote `generated_theme` into `Subject[sector]`. Then step 1 of `fix_sector_columns.py` moved it to `Subject[sector_resource]`.
   - **For a new batch, that route is no longer safe.** Step 1 runs whenever **any** row of `dublin_core_remaining` or `dublin_core_lot3` still has a raw portal value (`All`, `Statistics` or `Others`) in `Subject[sector_resource]`. When it runs, it rewrites `Subject[sector_resource]` on **every** row from `Subject[sector]`. On the existing rows, `Subject[sector]` now holds the catalog sector, so every existing dataset sector would be replaced by its catalog's sector.
   - **Instead, for a new batch:**
     1. Write `generated_theme` straight into `Subject[sector_resource]`, for the new nids only, through a change CSV. Repair malformed values with `data/sector_work/sector_units.csv`, and check each value against the vocabulary.
     2. Make sure no row is left with `All`, `Statistics` or `Others`.
     3. Only then run `fix_sector_columns.py --dry-run`. It should print "Step 1 - skipped".
2. **Catalog sector.** `transformation/llm_catalog_classifier_remaining.py` sends one request per merged catalog (`new_catalog_title`), with the member catalogs' titles, descriptions, ministries and sectors as context. It returns `generated_sector` into `remaining_catalog`, which goes to `Subject[sector]` on every dataset of that catalog.
3. **Repair and enforce.** `transformation/utils/fix_sector_columns.py` (`--dry-run` first):
   - **Repairs malformed values:**
     - the sector is repeated for every sub-sector;
     - a bare sub-sector goes to the one sector that lists it;
     - fragments go through `data/sector_work/sector_units.csv`.
   - **Applies overrides:**
     - per-dataset: `data/sector_work/dataset_sector_overrides.csv`;
     - per-catalog: `data/sector_work/catalog_sector_changes.csv`.
   - **Copies the catalog sector** to all of the catalog's datasets.
   - **Checks every value against the vocabulary** before writing.
4. **Duplicate sub-sectors.** Some sub-sectors appear under two sectors: Fisheries, Sericulture, Rajya Sabha, Lok Sabha, Drinking Water, Sanitation and Insurance. Each was given to one side by `transformation/utils/fix_duplicate_subsectors.py` (its `MOVE` dict). Where a sub-sector has the same name as a sector, the bare sector is used instead: `Census`, `Animal Husbandry`, `Economy` and `Textiles`.

### 6.2 What the current values show, and proposed rules for choosing by hand

**What was done.** Sectors were chosen by the LLM from the metadata, then repaired and corrected as above. The model was told to use only the vocabulary, in `Sector; Sub-sector` form, with a bare sector when no sub-sector fits.

In practice, most datasets got the sector of **what the data is about**. Rajya Sabha answers, for example, are mostly under their topic: Health, Agriculture, Labour, Women and so on. But 2,105 Rajya Sabha datasets carry only `Parliament Of india; Rajya Sabha`.

**Proposed rules, not yet agreed.** These need confirmation before anyone uses them:
1. Pick the sector by what the data measures, not by who publishes it.
2. Add a sub-sector only if one in the vocabulary really fits. Otherwise use the bare sector.
3. Use more than one pair only when the dataset really covers two areas.
4. Keep the vocabulary's own spellings, including its typos (`Corportae governance`, `District Adminstration`), so each term has one spelling.
5. The catalog sector is one sector for the whole catalog. Never set it per dataset.

### 6.3 Pitfalls

- `SECTOR_VOCAB` in `llm_batch_classifier.py` still lists the sub-sectors that were moved to the other side, so a new LLM run can bring them back. Re-run `fix_sector_columns.py` and `fix_duplicate_subsectors.py` after any new classification.
- `transformation/utils/backfill_dublin_from_keywords.py` and `fill_dublin_lot3_from_keywords.py` write the dataset theme into `Subject[sector]`. **Do not re-run them.** They break the catalog-sector rule.
- After changing a dataset's `new_catalog_title`, or a catalog's sector, re-run `fix_sector_columns.py` so `Subject[sector]` follows.
- Lot 1 (`dublin_core_metadata`) was not converted: both columns hold the dataset theme there.
- `text_generation/remaining_catalog_llm_results.csv` has rows of different lengths, so pandas cannot read it. Read it with the `csv` module.

**How to check:**
- Every value parses into vocabulary pairs.
- `Subject[sector]` has exactly one value per `new_catalog_title`.
- A sample of datasets per sector, read by a person, makes sense.

---

## 7. Source website (`Source`)

**Where it is stored:** Dublin `Source` / DCAT `dcterms:source`. It is empty on every row of all three lots today.

**Method (for now):** the source website is **supplied by the user**. It is not derived or guessed.
- Record it in one CSV, keyed at the level the user gives it. Suggested name: `data/source_websites.csv`.

  | Column | Holds |
  |---|---|
  | `level` | `publisher` or `catalog` or `dataset` |
  | `key` | ministry/department name, `new_catalog_title`, or `nid` |
  | `source_url` | the website |
  | `given_by` | who supplied it |
  | `date` | when |
- When writing, apply the most specific match: dataset, then catalog, then publisher. Write it to the lot tables and both all-lots tables. Rows with no match stay blank.
- Use the URL as given: the original source system (for example the ministry's own MIS or portal), not the data.gov.in landing page. The landing page already sits in `Identifier[landing_page]`.

**Possible later automation (not built):**
- The portal's `domain` field says which data.gov.in site holds the dataset. Values include `data.gov.in`, `tn.data.gov.in`, `karnataka.data.gov.in` and `smartcities.data.gov.in`.
- The portal's `datafile_url` for API-backed resources points at the source system.
- Many notes and descriptions name the source portal.

Either could propose values for the user to confirm.

---

## 8. Order of work for a new batch of datasets

1. Load the raw metadata into a raw table. Never edit it afterwards.
2. Download the files (section 0). Record failures; set `file_present`.
3. Headers → `Conforms To`, `headers_cleaned`, `header_count` (section 1).
4. Row count (section 2) and file size (section 3).
5. Temporal coverage: keep NIC's correct dates, then file, then title. Then:
   - check every range that is not about money against its file (the warning in 4.2);
   - trim plain calendar-year titles to that one year;
   - sample-check each ministry with `temporal_file_check.py` (section 4).
6. Spatial coverage: extract, then resolve with `--only-uuids`, then the publisher fallback, then the title correction (section 5).
7. Sector:
   1. Classify the datasets.
   2. Write each theme straight into `Subject[sector_resource]` for the new nids, leaving no `All` / `Statistics` / `Others`.
   3. Classify the catalogs.
   4. Run `fix_sector_columns.py --dry-run`; it must say "Step 1 - skipped". Then run it for real (section 6.1).
8. Source website from the user (section 7).
9. Rebuild the all-lots tables and exports: `transformation/utils/export_all_parallel.py`.

Write each bulk change as a change CSV (`lot, nid, field, old_value, new_value, reason`) before applying it. The CSV is the record of what changed and why.
