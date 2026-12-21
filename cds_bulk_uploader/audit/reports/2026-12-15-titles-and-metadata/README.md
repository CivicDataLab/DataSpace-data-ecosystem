# Titles and metadata (2026-12-15)

## What was audited

The 260 datasets published on DataKeep (production CivicDataSpace) on 2026-12-15, read through the Django
admin: their titles, then their geographies, descriptions, sectors, tags, licence, organisation, date of
creation and source website.

## How

```sh
python fetch.py            # published datasets -> out/datasets_published.json
python check_titles.py     # -> out/title_audit.json
python fetch_metadata.py   # dataset, metadata, resource and geography pages -> out/metadata.json
python check_metadata.py   # -> out/metadata_audit.json
python build_sheet.py      # both -> out/dataset_audit.xlsx, uploaded as the audit Google Sheet
```

The rules are the bulk uploader's (`cds_bulk/rules.py`), copied, plus checks for placeholders and spacing.
"Review" flags are heuristics for a person to judge.

## What was found

Datasets flagged by each check. A **rule** is a problem; a **review** flag is for a person to judge.

| Titles | Kind | Datasets |
| --- | --- | --- |
| Placeholder, never renamed | rule | 4 |
| Same title as another dataset | rule | 11 |
| Longer than 60 characters | rule | 49 |
| Characters the guidelines rule out | rule | 43 |
| Spacing | rule | 13 |
| Ends with a full stop | rule | 0 |
| Names a year | review | 110 |
| An abbreviation that may need spelling out | review | 82 |
| ALL CAPS or Title Case | review | 179 |

| Metadata | Kind | Datasets |
| --- | --- | --- |
| No geography | rule | 19 |
| Title names a place inside the geography | rule | 2 |
| Lists 10 or more states instead of the country | rule | 1 |
| Description missing, a placeholder, under 50 or over 1,000 characters, or the title | rule | 11 |
| No organisation | rule | 58 |
| Date of creation missing, unreadable or in the future | rule | 161 |
| Source website missing or not a web address | rule | 87 |
| No sector, no tags, no licence, or no files | rule | 0 |
| Geography is a state or region the title doesn't name | review | 37 |
| Lists a place and places inside it | review | 19 |
| Same description as another dataset | review | 28 |
| Title and tags point to another sector | review | 104 |
| Only one or two tags | review | 111 |
| Date of creation is the day the dataset was made on the platform | review | 31 |
| Other geography checks (too narrow, a language, the description) | review | 3 |

## Decisions

The findings went to the data team in the audit Google Sheet, whose "Before & After" tab became the list of
corrections: see `../2026-12-18-metadata-fixes/`.

## What was sent to the platform

Nothing: the audit only reads.

## Files

- `title_audit.xlsx`, `title_audit.json`: every published dataset's title and the checks it fails.
- `dataset_audit.xlsx`: titles and metadata, as uploaded to the Google Sheet.
- `metadata_audit.json`: every published dataset's metadata and the checks it fails.

The pages and lists read from the admin stay in `out/`, which git ignores.
