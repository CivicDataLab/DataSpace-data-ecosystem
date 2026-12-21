# HMIS health indicators by state (`ogd-hmis-2026`)

Four datasets of the Health Management Information System's item-wise state-level reports, as published on
data.gov.in, uploaded to production DataSpace as drafts on 2026-12-21.

| Key | Holds | File |
| --- | --- | --- |
| `hmis-state-monthly-2008-09-to-2016-17` | Each month's figures, FY2008-09 to FY2016-17 | 16.3 MB |
| `hmis-state-cumulative-2008-09-to-2016-17` | Running totals from April, same years | 17.2 MB |
| `hmis-state-monthly-2017-18-to-2019-20` | Each month's figures, FY2017-18 to FY2019-20, split by public, private, urban and rural facilities | 15.0 MB |
| `hmis-state-cumulative-2017-18-to-2019-20` | Running totals from April, same years and splits | 16.3 MB |

The files are nic-metadata-cleaning's `data/platform_upload/hmis_itemwise_state_level/publish/`. Each one joins
the monthly data.gov.in files listed in that folder's `manifest.csv` (108 files for 2008-17, 36 for 2017-20).

## Rebuild the workbook

```sh
cd cds_bulk_uploader
uv run python prepared_batches/hmis-state-level/build_workbook.py batches/hmis-state-level.xlsx \
    /media/aak/246AF1266AF0F580/nic-metadata-cleaning/data/platform_upload/hmis_itemwise_state_level
uv run cds-bulk check batches/hmis-state-level.xlsx
```

`build_workbook.py` holds every value of the workbook: the batch defaults, the four datasets' texts, the files,
and the descriptions of all 502 columns. Its output matches the uploaded workbook cell for cell, except the
`lists` sheet, which is built from whichever `dataspace/reference.json` is current (the uploaded workbook's came
from dev's lists). The workbook itself stays in `batches/`, which git ignores.

## Decisions

The user's, 2026-12-21:

- **Four datasets, one file each.** Monthly figures and running totals are kept apart, and so are the two
  reporting formats (2008-09 to 2016-17, and 2017-18 onwards, which renumbered the items and added the
  facility splits).
- **Sector: Urban Development.** Production DataSpace has no health sector.
- **Licence: Government Open Data Licence – India** (data.gov.in). `date_of_creation` is blank: the source
  doesn't state one.
- **Geographies: `India`**, not the 35 states and union territories the files cover.
- **Titles name the system** ("HMIS health indicators by state, …"), though the guidelines spell
  abbreviations out. They are 61 to 64 characters, over the guidelines' 60 (a warning).
- **Descriptions are paragraphs**, never lists.

Proposed by Claude and not yet confirmed by the user:

- **The project and keys** above. The project is kept apart from `ogd-other-datasets-2026`, a different
  workbook.
- **Source Website: `https://nrhm-mis.nic.in/hmisreports/frmstandard_reports.aspx`**, the HMIS portal the
  data.gov.in records name. The user never chose one; it can change on the drafts until they are published.

## What the texts rest on

Each caveat and column note states something seen in the files or in the data.gov.in records:

- (Period, S.No., Type) identifies a row in every file. Every state value is a whole number, `NA` or blank.
- The source marks every figure provisional, as it stood on a date that varies by year: 19 September 2015
  (2008-09 to 2013-14), 29 January 2016 (2014-15), 12 May 2017 (2015-16), 15 March 2019 (2016-17 and 2017-18),
  10 January 2020 (2018-19) and 6 November 2020 (2019-20).
- `NA` (not available): monthly, 52% of cells in 2008-09, falling to about 19% from 2013-14; cumulative, 48%
  falling to about 16%. From 2017-18, about 44% overall: 8 to 9% of state totals, 49 to 60% of the splits.
- "Andhra Pradesh Old" is filled until 2013-14; Andhra Pradesh and Telangana from 2014-15.
- Six items were added in 2015-16 (452 rows a month, then 458).
- Some stock figures, mostly "5. Total Stock", are below zero.
- The 2008-17 files head the section column "District"; it holds the section of the reporting format.

## Uploads

Every run's folder is under `.runs/ogd-hmis-2026/` (git ignores it), with its `upload.log`.

| Run | Where | What happened |
| --- | --- | --- |
| `20261221-091708` | dev | Signed in; DataSpace refused every `addDataset` ("You don't have permission to create a dataset"). Nothing created |
| `20261221-092605` | production | 4 drafts made in 48 calls |
| `20261221-111208` | production | Geographies changed to `India`, 16 calls; still drafts |

The production drafts: `5c9a88b8-669d-40e7-8d78-33022b14523c`, `49b301ce-62a8-4c6e-933b-9f80262812fa`,
`26328df2-f530-4972-b622-ec3a477067c9`, `99794fd8-8ff3-4042-8caf-8a1dd87637d1` (in the order of the table at the
top). Production's store is `.runs/prod/ledger.db`; run against production with
`DATASPACE_URL=https://api.datakeep.civicdays.in` and `CDS_LEDGER_PATH=.runs/prod/ledger.db`.

**Not sent yet:** the new titles, the paragraph descriptions and the renamed resources (about 12 calls, no file
sent again). They wait for the user's go-ahead.
