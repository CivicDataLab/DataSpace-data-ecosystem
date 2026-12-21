# DataKeep audit

Audits of datasets already on the platform, read from the DataKeep Django admin
(`https://api.datakeep.civicdays.in/admin/`). Self-contained: it does not import the bulk uploader and can be
moved to its own repository.

- **Read only.** `admin_client.ReadOnlyAdmin` signs in once (the only POST) and then allows GET only. No admin
  action, form or save is ever sent.
- **Credentials:** `django_user` and `django_pass` from `.env` (the parent folder's, or set `ENV_FILE` in
  `admin_client.py`). Never printed or logged.
- **Two folders.** The scripts write to `out/`, which git ignores: dumps, downloaded files, raw pages, backups
  and logs. Each audit's results go to `reports/<YYYY-MM-DD>-<topic>/`, which git keeps (last section).
- **Writing to the platform** is `apply_fixes.py` alone, only with `--go` and the user's go-ahead each time
  (`fix-plan.md`).

## Titles (2026-12-15)

```sh
python fetch.py          # published datasets -> out/datasets_published.json (~3 min, paced)
python check_titles.py   # offline checks -> out/title_audit.json
```

## Metadata (2026-12-15)

```sh
python fetch_metadata.py   # caches dataset, metadata, resource and geography pages in out/raw/ (~15 min), -> out/metadata.json
python check_metadata.py   # offline checks -> out/metadata_audit.json
python build_sheet.py      # titles + metadata -> out/dataset_audit.xlsx, uploaded as a Google Sheet
```

Geography is checked against the title: the platform's own place names (countries and states only; it has no
districts or cities), plus Indian cities and languages mapped to their states (`CITIES`, `LANGUAGES` in
`check_metadata.py`). Sector fit is a keyword heuristic (`SECTOR_WORDS`). Date of creation and source website are
marked required on the platform but not enforced, so a missing one is a rule problem.

Rules are copied from the bulk uploader's `cds_bulk/rules.py` (60 characters, forbidden characters, full stop,
duplicates) plus placeholder titles and spacing. Review flags (year, abbreviation, sentence case) are
heuristics for a person to judge. The platform has no update-frequency field, so every year is a review flag.

## Fixes from the "Before & after" tab (dry run, 2026-12-18)

```sh
python plan_fixes.py                     # offline: out/before_after.json + snapshot -> out/fix_plan.json, out/fix_dry_run.xlsx
python plan_fixes.py --xlsx sheet.xlsx   # same, from a fresh download of the sheet (keeps the Admin links)
python changes_json.py                   # offline: per dataset, complete metadata before and after -> out/fix_changes.json
python check_after.py                    # offline: admin form rebuilt from the JSON; audit re-run on "after" -> out/after_check.json
```

## Full dump, files and the time-period review (2026-12-18)

```sh
python dump_all.py                         # GET only: every dataset's form, metadata and resources -> out/dump-<day>/dump.json
python fetch_files.py --datasets ids.txt   # GET only: the data files (S3 links are used at once, never stored)
python read_files.py                       # offline: columns, rows, years in each file -> files_summary.json
python build_packets.py                    # offline: one evidence packet per published dataset -> review/batch_NN.json
#   (the review itself: one Haiku agent per batch, following review_periods.md -> review/result_NN.json)
python check_periods.py                    # offline: answers checked against the files -> review/periods_checked.json
python build_fix_changes.py                # offline: sheet + extra_fixes.json + period_decisions.json -> out/fix_changes.json
```

`period_decisions.json` holds the decisions on the review (accepted, rejected, held, by tier) and
`extra_fixes.json` the titles and descriptions written for the rows with a blank After. Both are hand-written.

`apply_fixes.py` then applied the plan on 2026-12-18 (`fix-plan.md` §10; `reports/2026-12-18-metadata-fixes/`).

## Title vs description review (2026-12-21)

For the published datasets the "Before & After" tab has no Title row for (18 on 2026-12-21):

```sh
# save the tab (get_values JSON) to out/sheet-<day>/before_after_values.json and today's published list
# (GET only) to out/sheet-<day>/published_list.json, then:
python build_title_review.py   # offline: evidence per dataset -> out/sheet-<day>/review/titles_batch_NN.json
#   (the review itself: one Haiku agent following review_titles.md -> review/titles_result_NN.json)
python title_review_rows.py    # offline: checked decisions -> out/sheet-<day>/new_rows.json, rows for the tab

## Saving an audit's results (every audit's last step)

```sh
python save_report.py 2026-12-28-tags out/tag_audit.xlsx out/tag_audit.json
python save_report.py 2026-12-28-tags out/fix_log_2026-12-28.jsonl=fix_log.jsonl   # saved as fix_log.jsonl
```

This makes `reports/2026-12-28-tags/`, copies the files in, and starts its `README.md`: what was audited, how,
what was found, the decisions, and what was sent to the platform. Fill the README in. Save what a person reads:
the sheets, the plans, the decisions, and the log of what was sent. Dumps, downloaded files, raw pages and
backups stay in `out/`.

The repository is public, so `save_report.py` copies nothing when any file holds an email address, a token, a
cookie or a password, is over 5 MB, or isn't a .xlsx, .csv, .json, .jsonl, .md or .txt file. A saved admin
page (`out/sample_change.html`) has all of these. A file the guard refuses stays in `out/`, or has the names
taken out first.

| Report | What |
| --- | --- |
| [2026-12-15-titles-and-metadata](reports/2026-12-15-titles-and-metadata/) | The titles and metadata of 260 published datasets: checks only |
| [2026-12-18-metadata-fixes](reports/2026-12-18-metadata-fixes/) | 237 datasets corrected through the admin, from the sheet and the period review |
| [2026-12-21-title-review](reports/2026-12-21-title-review/) | Title vs description for 18 datasets; 3 titles applied |
