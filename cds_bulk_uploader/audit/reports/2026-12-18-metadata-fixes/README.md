# Metadata fixes (2026-12-18)

## What was audited

The corrections in the audit Google Sheet's "Before & After" tab, for the datasets published on DataKeep. They
were checked against a full read of every dataset (its form, metadata and files) on 2026-12-18. The titles' time
periods were checked against the years inside the downloaded files.

## How

```sh
python plan_fixes.py          # the tab + the 2026-12-15 snapshot -> out/fix_plan.json, out/fix_dry_run.xlsx
python check_after.py         # the audit re-run on the "after" values -> out/after_check.json
python dump_all.py            # every dataset's form, metadata and resources -> out/dump-2026-12-18/
python fetch_files.py         # the data files
python read_files.py          # columns, rows and years in each file
python build_packets.py       # an evidence packet per dataset, for the period review (review_periods.md)
python check_periods.py       # the review's answers checked against the files -> periods_checked.json
python build_fix_changes.py   # tab + extra_fixes.json + period_decisions.json -> out/fix_changes.json
python apply_fixes.py --next 300 --go   # one admin save per dataset, read back after each
python sheet_update.py        # the results written back to the tab
```

`../../fix-plan.md` explains each step and every choice. Its §8 covers the dump and the period review, §9 the
deferred decisions, and §10 the application.

## What was found

- **247 datasets are in the plan, and 237 were saved.** The changes were to titles (235), descriptions (10) and
  geographies (24).
- **Where the changes came from:** the tab (226 datasets); the period review (65: tier A 46, B 8, C 10, D 1); and
  7 titles written where the tab's After was blank. A dataset can have more than one source.
- **Held, not sent:**
  - the two "Microsoft PARIKSHA, India", which have the same title and the same file;
  - the two the file checks held: Sample prompt library, and NASADEM Bihar, which holds Odisha's data.

  The plan's other entries had nothing to change, only warnings or proposals. 17 of the tab's rows were not
  applied.
- **The audit re-run on the "after" values** (`after_check.json`):
  - Fixed: 30 over-long titles, 39 with characters ruled out, 13 spacing, 8 duplicates, 6 missing geographies,
    3 descriptions, and the 2 too-broad and 1 all-states geographies.
  - Still flagged: 357 findings with no correction in the tab, chiefly 161 dates of creation, 87 source
    websites and 58 organisations.

## Decisions

- **The user set aside the uploader's "never edit a published dataset" rule** for these metadata corrections
  only (2026-12-18). Every save sends the dataset's complete form.
- **On the period review:** `../../period_decisions.json` records what was accepted, rejected or held, by tier.
  `../../extra_fixes.json` holds the titles and descriptions written for blank Afters.
- **Deferred by the user** (`fix-plan.md` §9): budget-year titles, titles over 60 characters, PARIKSHA, the held
  proposals, and problems in the data.

## What was sent to the platform

**237 datasets changed, 2026-12-18, 09:50 to 10:26 UTC**, through the admin change form, with the user's
go-ahead:
- the pilot (Bangkok budget details, `501422ec`), then 10, then 226;
- none skipped for drift, and no send failed;
- every dataset read back after its save: the form equals what was sent, only the planned fields changed, the
  metadata items and files are unchanged, and it is still published.

The tab was then updated with what was applied (`sheet_update.json`).

**Roll back** a dataset with `python apply_fixes.py --rollback <id> --go`. It sends the backup in
`out/fix_backups/<id>.json`, which git ignores, as are the full per-dataset records in `out/fix_log/`.

## Files

- `fix_dry_run.xlsx`, `fix_plan.json`: the tab's rows matched to datasets, and the dry run.
- `after_check.json`: the audit re-run on the "after" values.
- `periods_checked.json`: the period review's answers, checked against the files.
- `fix_changes.json`: the plan that was applied. For each dataset it has the complete form before and after,
  and where each change came from.
- `fix_log.jsonl`: one line per dataset saved: what was sent, the platform's answer, and the read-back checks.
- `sheet_update.json`: what was written back to the tab.
