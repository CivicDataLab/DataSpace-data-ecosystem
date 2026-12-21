# Title review (2026-12-21)

## What was audited

The 18 published datasets that the audit sheet's "Before & After" tab has no Title row for. Each title was read
against its description and files. The published list (GET only) had not changed since 2026-12-18: 261
datasets, the same titles.

## How

```sh
python build_title_review.py   # evidence per dataset -> out/sheet-2026-12-21/review/titles_batch_01.json
#   the review: one Haiku agent following ../../review_titles.md -> titles_result_01.json
python title_review_rows.py    # checked decisions -> out/sheet-2026-12-21/new_rows.json, rows for the tab
python build_title_fixes.py    # the titles to apply -> out/fix_changes_2026-12-21.json
python apply_fixes.py --plan out/fix_changes_2026-12-21.json --ids <id> --go
```

`../../fix-plan.md` §11 has the details.

## What was found

- The review flagged 12 of the 18; each was checked against the description and files.
  - 1 rejected: Justices of the Supreme Court, whose "1950-2019" is the appointment years.
  - 8 went to the tab as rows 304 to 311, "To decide": Assamese poems, BHRAM-IL (three datasets), IndicSafe,
    Kangri-Hindi Dataset, odia-arc and XL-Sum.
- Found while checking:
  - The three BHRAM-IL files hold 48 health questions each, while their description describes the full
    36,047-question benchmark.
  - XL-Sum's geography is India, but its data covers 44 languages.
- The user typed new titles for Pali and Dogri into the After of their Geography rows (293, 296). The titles
  moved to new Title rows (301, 303), and Kangri Dataset, which had no row, got one (302).

## Decisions

- **Rows 301 to 303 applied**, with the user's go-ahead ("yes go for it"):

  | Dataset | Before | After |
  | --- | --- | --- |
  | `2e97e3e2` | Dogri Dataset | Dogri-Hindi Parallel Text Corpus |
  | `44669ce4` | Pali | Pali Buddhist Verses |
  | `f03bd4b0` | Kangri Dataset | Kangri-Hindi Parallel Text Corpus |

- **Rows 304 to 311 are not sent.** Each needs the user's decision, then their go-ahead.

## What was sent to the platform

3 titles, 2026-12-21 at 08:53 UTC, one admin save each, Dogri first as a pilot. Each was read live
beforehand and matched the plan. Afterwards each was read back: only the title changed, the metadata and files
are unchanged, it is still published, and the admin history says "Changed Title.". Rows 301 to 303 say
"Applied 2026-12-21".

**Roll back:** `python apply_fixes.py --plan out/fix_changes_2026-12-21.json --rollback <id> --go`.

## Files

- `titles_result.json`: the review's answers for the 18 datasets.
- `new_rows.json`: the rows added to the tab, and the one rejected.
- `fix_changes_2026-12-21.json`: the plan for the three titles.
- `fix_log.jsonl`: the three saves: what was sent, the platform's answer, and the read-back checks.
