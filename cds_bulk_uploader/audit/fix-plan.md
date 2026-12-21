# Applying the audit's "Before & after" fixes: plan and dry run (2026-12-18)

Source: Google Sheet "DataKeep dataset audit: titles and metadata, published datasets, 2026-12-15 (v2)", tab
"Before & after", 284 rows, read on 2026-12-18 into `out/before_after.json`. **Nothing has been sent to the
platform.** The dry run (`python plan_fixes.py`) is offline. It compares the sheet with the 2026-12-15 snapshot
in `out/`.

**Decision, 2026-12-18:**
- **Rule 3 is set aside for these metadata corrections.** CLAUDE.md's hard rule 3 forbids editing a published
  dataset; for this job, editing is allowed.
- **Each update sends the dataset's complete metadata after the change.**
- **`out/fix_changes.json` holds that record for each dataset, before and after.** Build it with
  `python changes_json.py` after `plan_fixes.py`.
- **Route: the Django admin form** (option A in §5), chosen later the same day.
  - Each save sends the **whole** dataset form, all 13 fields, rebuilt from the "after" record.
  - Metadata items (Source Website, Date of Creation, Source identifier) are separate admin records. A dataset
    save leaves them as they are, so they are not sent.

**Completeness check, 2026-12-18** (`python check_after.py` writes `out/after_check.json`):
- **The sheet is unchanged** since the morning read: 284 rows, 0 differing cells.
- **The form check passes.** All 230 cached admin forms have the same 13 fields and no others. Every before and
  after form rebuilds exactly from `fix_changes.json`.
- **Nothing is missing from the tab.** Every flagged title, geography or description problem among the 260
  published datasets has a row. Rule problems go from 459 to 370.
- **The changes create two new problems:**
  - 11 titles go over 60 characters; with the 19 already over, that makes 30.
  - The PARIKSHA pair would share a title.
- **Problems still open because the sheet gives no After:**
  - 13 datasets with no geography;
  - 11 descriptions, including 3 that only stop matching the title because the title changes;
  - 4 placeholder titles;
  - 3 duplicate titles.
- **Outside the tab, because it has no column for them:**
  - date of creation missing or wrong (161 datasets);
  - source website missing or wrong (87);
  - no organisation (58).
- **Review flags:** 239 clear. The new ones (12 "case", 1 "year", 1 "too narrow") are names, a year range and a
  five-state dataset, so they are fine.

## 1. Can this folder's uploader (`cds-bulk`) update these datasets? No.

| Why not | Where |
|---|---|
| Every target is **published**. DataSpace's `updateDataset` and `addUpdateDatasetMetadata` refuse any dataset that is not a draft. | DataSpaceBackend `api/schema/dataset_schema.py` (status checks in both mutations) |
| The copied uploader gets round that by unpublishing, editing and republishing. cds-bulk deliberately forbids this: it skips published datasets, and `guard.py` refuses publish and unpublish outright. | `cds_uploader/mapper.py`, `cds_bulk/flows.py`, `cds_bulk/guard.py`, CLAUDE.md hard rule 3 |
| It can only address datasets it made itself. It finds them through its store, keyed by (project, key), or by the Source identifier `dataspace-bulk/<project>/<key>`. It has no "update dataset <uuid>" entry point. | `cds_bulk/adoption.py`, `cds_runner/ledger` |
| Its updates replace whole records. `updateDataset` sends the title, description, tags, licence and access together. `addUpdateDatasetMetadata` replaces every metadata item, sector and geography. A one-field fix would need every other field rebuilt from a workbook. | `cds_uploader/mapper.py` (`_update_dataset`, `_update_metadata`) |

What the uploader can update is its **own drafts**: their metadata, new files and changed files. Nothing else.

**Where the platform claims here come from.** They come from a copy of DataSpaceBackend's source: the `dev` branch
at merge commit `bd8fcfc`, dated 2026-12-09, cached on 2026-12-15. That covers the draft-only mutations, links
that resolve by `public_id`, the publish check, and when search is re-indexed. Which version DataKeep runs is not
known, so the pilot (§6, step 3) is where these claims get confirmed.

## 2. Which platform each tool points at

| | Host |
|---|---|
| The sheet's Admin links (all 284) and the audit scripts | `https://api.datakeep.civicdays.in` (DataKeep) |
| cds-bulk, per `.env.example` and `dataspace/reference.json` | `https://dev.api.civicdataspace.in` (dev) |
| cds-bulk, per `.env` | not checked: `.env` is never read. Please confirm `DATASPACE_URL` yourself. |
| cds-bulk's store `.runs/ledger.db` | not bound to any DataSpace yet (`ledger_meta` is empty, 0 datasets, 0 calls) |

So even apart from §1, cds-bulk is aimed at a different deployment from the one these datasets live on.

## 3. Matching rows to datasets

- **By the dataset UUID in each row's Admin link**, never by title. Titles repeat: "NASADEM SRTM Digital
  Elevation Model" three times, and "Mission Antyodaya 2020". All 284 links point at DataKeep, and all 239
  datasets are in the snapshot.
- **The Before value must equal what the snapshot holds.** Titles are compared exactly. Geographies are
  compared as a set of place ids. A mismatch marks the row "stale" and it is not applied.
- **Geography names go to DataKeep's own place ids** (`out/metadata.json`, 233 places; each name and type is
  unique). A name the platform doesn't have blocks the row. `dataspace/reference.json` is not used, because its
  ids are dev's.

## 4. Dry run results (against the 2026-12-15 snapshot)

| Field | Apply | Skipped: no After (needs source info) |
|---|---|---|
| Title | 228 | 8 (4 placeholder titles, 4 duplicates needing an area) |
| Geography | 24 | 13 (no geography; 2 places the platform lacks) |
| Description | 0 | 11 (no row has an After) |

- **No row is stale or blocked.** All 252 changes match the snapshot.
  - This proves less than it sounds. The sheet was built from this same snapshot, so a match only shows that the
    ids resolve and nobody edited the Before cells.
  - It says nothing about the platform today. Three days have passed, and the data team edits these datasets by
    hand.
  - The real guard is the live re-read just before each save (§6, step 2).
  - If you want a fresh comparison first: run `fetch.py`, then `fetch_metadata.py` after clearing `out/raw/`
    (read-only, signs in, about 18 minutes), then this dry run again. That needs your go-ahead.
- **230 saves, one per dataset.** 22 datasets change both title and geography in one save.
- **Each save changes only `title`, `geographies` or both.** The other 11 admin form fields are sent back as they
  are, with one side effect:
  - **16 descriptions lose their leading or trailing spaces.** Django's admin form trims them on save.
  - Line breaks inside the 22 descriptions that have them survive a scripted save.
- **Renaming should keep public links working.** Per the source, links resolve by `public_id`, and the legacy
  `slug` field stays as it is.

**Decide before applying:**

1. **Rows 51 and 141 would give two datasets the same title, "Microsoft PARIKSHA, India".**
   - Row 51: `c8340221-…`, no organisation, now "Microsoft PARIKSHA".
   - Row 141: `f7129164-…`, CivicDataLab, now "Microsoft: PARIKSHA".

   They look like the same source published twice:
   - same description;
   - same file, `pariskha_prompts_combined.csv`;
   - added 2025-12-09 and 2026-05-22;
   - they differ in sector (Gender, Law And Justice) and metadata.

   The audit missed this pair because its duplicate check kept the colon; the fix removes it. I suggest holding
   both rows. Whether to retire one is the data team's call; nothing here deletes or unpublishes.
2. **30 After titles exceed the data team's 60-character guideline** (61 to 75). They are within DataSpace's
   300-character limit, so this is a style call: apply as written, or shorten them first.

Files:

- `out/fix_dry_run.xlsx`: tabs Summary, Rows (every sheet row with its action and reason) and Saves (one per
  dataset).
- `out/fix_plan.json`: each save with the full admin form before and after. The "before" is the rollback copy.

## 5. Ways to apply

**A. Django admin change form, one save per dataset (recommended).**
- Edits the published dataset in place. Nothing is unpublished, search isn't emptied, and files keep their
  versions.
- The admin account sees Save on these forms, so it can change them. Each save is recorded in Django's admin
  history.
- Reverses the audit's "GET only" rule, so it needs your sign-off. It also goes beyond "the data team maintains
  published datasets by hand"; tell me if they should do it themselves instead (option C).

**B. GraphQL: unpublish, edit, republish.**
- Needs a separate script. cds-bulk refuses this by design.
- None of the 230 would fail DataSpace's publish check, so none would be stuck as a draft.
- But each dataset leaves the public site and the search index for a moment.
- Every file of every dataset gets a version bump on republish.
- A crash mid-run leaves a dataset unpublished.
- The account must be allowed to change each dataset; 49 have no organisation.
- **Both mutations replace more than the field being fixed.**
  - `addUpdateDatasetMetadata` replaces every metadata item: date of creation, source website, source
    identifier.
  - `updateDataset` always rewrites the tags.
  - So a script that sent only the title or geography could wipe tags and metadata. It would first have to read
    every metadata item's id, which the dry run did not collect.

**C. The data team edits them by hand** from `fix_dry_run.xlsx` (Saves tab, with admin links). Slow, about 230
forms, but it matches the standing decision. One catch: the admin shows the description in a one-line box, so
saving any of the 22 descriptions that have line breaks loses them.

## 6. Steps for option A (nothing runs until you say so)

1. **Freeze the sheet.** Re-download it and re-run the dry run:

   ```sh
   python plan_fixes.py --xlsx sheet.xlsx
   ```

   Settle the two decisions in §4.
2. **Write `apply_fixes.py`** in `audit/`, kept separate from `admin_client.ReadOnlyAdmin`, which stays GET-only.
   It needs your go-ahead for each run, and it:
   - signs in to the DataKeep admin with `django_user`;
   - for each save, gets a fresh change form;
   - refuses the save unless **every** form field still equals `form_before`, so a dataset edited by anyone since
     2026-12-15 is skipped and reported;
   - writes a backup to `out/fix_backups/<id>.json`;
   - posts `form_after` with a fresh CSRF token;
   - accepts only a redirect with Django's "was changed successfully" message;
   - reads the form again to confirm the new values, allowing for the trimmed description;
   - logs to `out/fix_log.jsonl`.

   It stops at the first unexpected answer (a validation error, a login page, a 4xx or 5xx). It runs slowly:
   about 3 requests per dataset with a pause between, roughly 10 minutes for all 230. Rollback posts
   `form_before` the same way.
3. **Pilot one dataset:** rows 7–8, `501422ec-…`, "Bangkok Budget Details", which changes title and geography.
   You then check:
   - the public page;
   - its old link;
   - search by the new title;
   - the geography filter.

   The platform re-indexes search before saving geographies. Whether the index catches up is the thing to
   check.
4. **Then 10 datasets, then the rest,** each step with your go-ahead.
5. **Re-audit.** Run `fetch.py`, then `fetch_metadata.py` after clearing `out/raw/`, then the checks. Confirm 0
   stale and 0 to apply. Mark the sheet's rows as applied only if you want that.

## 7. What I need from you

- **Option A, B or C.** For A: that write access through the admin is OK, as a change to the audit's GET-only
  rule.
- **That DataKeep (`api.datakeep.civicdays.in`) is the platform to change.**
- **Rows 51 and 141:** hold both, or say which title each should get.
- **The 30 titles over 60 characters:** apply as written, or shorten first.

## 8. Update, 2026-12-18: full dump, time periods, and the blank Afters

**Live read (GET only).** The 2026-12-18 dump has 457 datasets: 261 published and 196 draft. Since
2026-12-15, no published dataset has changed and none has been unpublished. One was newly published
("SurakshaEval", 2026-12-16). Every save below is built against this read: `out/fix_changes.json`, with the
2026-12-15 version kept as `out/fix_changes_2026-12-15.json`.

**Time periods.** 12 Haiku agents read an evidence packet for each published dataset (columns, date columns,
year headers, PDF first pages, file names, description). `check_periods.py` checks their answers against the
files. I re-read every doubtful one in full. The decisions are in `period_decisions.json`, by tier:

| Tier | What | Applied | Count |
| --- | --- | --- | --- |
| A | a period added where the title had none | yes | 46 |
| B | the planned title's period was wrong; corrected from the whole file | yes | 8 |
| C | the same years, written as financial years ("2018-2026" -> "2018-19 to 2025-26") | yes | 10 |
| D | budget documents: keep the budget years, or widen to the earlier years' actuals in the tables | budget years kept | 8 |
| hold | data problem, weak evidence, or a corpus (no period by the rule); proposal only | no | 10 |

The 9 titles with an en dash in the period are kept as they are, because changing only the dash would add
9 saves.

**Blank Afters.** Titles and descriptions are written from the files in `extra_fixes.json`: 7 titles and
10 descriptions. Two are held: rows 11 and 113.

**Totals.**
- 237 datasets to save: 235 titles, 10 descriptions, 24 geographies.
- 2 held: the PARIKSHA pair, rows 51 and 141.
- 47 titles go over the data team's 60 characters, 20 of them because of the added period.
- Each change names its source: sheet row, written on 2026-12-18, or period review with its tier.
- Every "after" rebuilds the admin form and differs from "before" only in the changed fields.

**Data problems found (not title fixes; for the data team):**
- **English-Malayalam parallel corpus (row 52):** both files are a 386-byte S3 "Request has expired" error
  page, not the corpus.
- **NASADEM "Bihar" (row 113):** the file holds Odisha's 314 blocks, the same data as the Odisha dataset.
- **NASADEM Himachal Pradesh (row 72):** the "Mean Slope and Elevation" file holds drainage density.
- **Sample prompt library (row 11):** the file is the ParakhAI user manual.
- **Odia text dataset (row 25):** the file holds only a link to Hugging Face.
- **Bangkok budget details:** the file has the first 1,000 of 15,876 projects.
- **Assamese farmer queries (rows 5-6):** 8 of the 12 questions are about women's health. Only 2 are
  about farming.
- **PM POSHAN (9ad84b03):** the CSV covers 2016-17 to 2020-21, while its name and description say 2019-20 to
  2023-24.
- **"Assam Health Indicators 2020" (bdf543fd):** the file holds health-department tender records.

**Background knowledge, to confirm.** These facts don't come from the files; each is marked in its evidence:
- Section 66A was struck down in 2015 (Pending cases description).
- Bangkok's budget year 2567 runs October 2023 to September 2024.
- HCES 2023-24 fieldwork dates.
- NFHS-5 ran 2019-21.

## 9. Deferred: to fix after the updates (user, 2026-12-18)

The updates go ahead without these. Each needs a decision or the data team:

1. **Budget titles (tier D, 8 datasets):** keep the budget years (applied), or widen to the earlier actuals.
   See `period_decisions.json`.
2. **Assamese "farmer queries" (8ecb5aa1):** the sheet's title says farming, but 8 of the 12 questions are
   about women's health. Proposed: "Women's health and welfare scheme questions in Assamese, Assam".
3. **English-Malayalam corpus (f07c7047):** its files are S3 error pages. It gets its new title; the files need
   uploading again.
4. **47 titles over 60 characters:** applied as written; shorten later if wanted.
5. **PARIKSHA pair (rows 51 and 141):** held, not sent.
6. **9 titles with an en dash in the period:** left as they are.
7. **Background facts to confirm:**
   - Section 66A was struck down in 2015;
   - Bangkok's budget year 2567 runs October 2023 to September 2024;
   - the HCES 2023-24 fieldwork dates;
   - NFHS-5 ran 2019-21.
8. **Geography oddities not in the sheet:**
   - India listed with a state inside it: CLASSER, Pali, Sample prompt library, "New dataset 31 Aug 2026";
   - SDG NER missing Tripura;
   - Dogri set to Himachal Pradesh;
   - multilingual sentiment set to Odisha only.
9. **The 10 held period proposals** (`period_decisions.json`, tier hold): PM POSHAN, "Assam Health Indicators
   2020", India Justice Report, Women's health Assam, Bangkok fire report, fisheries handbook, Assam
   boundaries, KHOJ Telangana, East Tusom, Manipuri handwriting.
10. **Data problems for the data team:**
    - NASADEM "Bihar" holds Odisha's data (held, row 113);
    - NASADEM Himachal Pradesh's slope file holds drainage density;
    - the prompt library file is the ParakhAI manual (held, row 11);
    - the Odia text dataset is only a link;
    - Bangkok budget has 1,000 of 15,876 projects;
    - the 13 datasets with no geography (rows left blank on purpose).

## 10. Applying (2026-12-18)

`apply_fixes.py`, as in §6:
- it reads fresh and refuses any drift;
- it backs up to `out/fix_backups/`, posts the form, checks the result, and logs to `out/fix_log.jsonl`.
- **Pilot:** Bangkok budget details (501422ec), which changes title, description and geographies.

**Pilot result: done 2026-12-18 at 09:50 UTC.**
- The admin answered with a redirect and "The Dataset “Budget details, Bangkok (Buddhist year 2567)” was
  changed successfully."
- The admin history says "Changed Title, Description and Geographies.", so no other field changed.
- Read back:
  - the form equals what was sent;
  - the metadata items and files are unchanged;
  - the dataset is still PUBLISHED.
- The public search (`/api/search/dataset/?query=Bangkok`) shows the new title, with geographies
  ["Bangkok"] only. So the index caught up with the geography change.
- The full record is in `out/fix_log/501422ec-….json`, and the backup in `out/fix_backups/`.
- The first try failed before any data was sent (httpx would not encode the form); the read-back showed the
  dataset unchanged. The form is now URL-encoded the way a browser sends it, and any error in sending is
  logged too.

**All done: 237 of 237 datasets applied, 2026-12-18, 09:50 to 10:26 UTC.**
- Runs: the pilot, then 10 (`--next 10 --go`), then the remaining 226 (`--next 300 --go`).
- No dataset was skipped for drift, and no send failed.
- Every dataset was read back after its save:
  - the form equals what was sent;
  - only the planned fields changed (title 235, description 10, geographies 24);
  - the metadata items and files are unchanged;
  - it is still PUBLISHED.
- Held, not sent: the two "Microsoft PARIKSHA, India" (same title and same file), and the two the file
  checks held (Sample prompt library; NASADEM Bihar, which holds Odisha's data).
- Logs: `out/fix_log.jsonl`, one file per dataset in `out/fix_log/`, and backups in `out/fix_backups/`.

**Sheet updated (2026-12-18):** the "Before & After" tab of the CDS copy
(`1oc-YQNoVvy3MV3GzcTJlOj6YogH6pbn0ZJsqNQ2IbAk`), built by `sheet_update.py`. Nothing went into a new tab
(the user's choice).
- **E, After:** 80 cells now hold what was applied: blank Afters written from the files, and periods
  added or corrected.
- **G, Found by:**
  - "Metadata audit": the tab's own rows;
  - "File check": found by reading the downloaded files;
  - "Metadata audit + file check": a metadata row whose applied value, or open question, came from the files.
- **H, Status, 2026-12-18:** one of the following.
  - Applied; Applied with "to check" or "to decide";
  - Held; Left as is;
  - To decide; To check; Note; For the DataSpace team.
- **I, Note:** the evidence, the sheet's old After where it changed, and any problem or proposed title.
  A finding about a row the tab already has goes in that row's Note.
- **J, CivicDataSpace link:** each dataset's public page, `https://civicdataspace.in/datasets/<id>`, on 298 rows
  (all but the SHA-256 row). The id form outlives a title change; the site redirects it to its own address.
  One page was opened to check (SurakshaEval, 2026-12-18: right title). All 247 datasets linked are published.
  Checked by checksums of the column against `sheet_update.py`'s output: they match.
- **Rows 286 to 300 (new):**
  - two titles changed only by the file checks;
  - four Union budget titles to decide;
  - seven geographies to check;
  - the soil moisture note;
  - the SHA-256 note for the DataSpace team.
- Checked by reading the tab back: all 300 rows match, cell for cell.

To roll back a dataset:

```sh
python apply_fixes.py --rollback <id> --go
```

## 11. 2026-12-21: Pali, Dogri, Kangri and the title vs description review

- **No change since 2026-12-18.** Today's published list (GET only) matches: 261 datasets, the same titles.
- **Pali and Dogri.** The user typed new titles into the After of their Geography rows (293, 296). Those cells are
  left as they are, with a Note. The titles are in new Title rows (301, 303), status "To apply".
- **Kangri Dataset** (f03bd4b0) had no row. It gets "Kangri-Hindi Parallel Text Corpus" (row 302), status "To
  apply", worded like the Dogri title.
- **Haiku review** of the 18 datasets with no Title row (`review_titles.md`): 12 flagged. Each was checked against
  the description and files.
  - 1 rejected: Justices of the Supreme Court. "1950-2019" is the appointment years.
  - 8 more rows, status "To decide": Assamese poems, BHRAM-IL x3, IndicSafe, Kangri-Hindi Dataset, odia-arc,
    XL-Sum.
  - Found while checking: the three BHRAM-IL files hold 48 health questions each, while the description describes
    the full 36,047-question benchmark.
  - Found while checking: XL-Sum's geography is India, but its data covers 44 languages.
- **Applied 2026-12-21, with the user's go-ahead ("yes go for it"): rows 301 to 303, title only.** Dogri
  (2e97e3e2), Pali (44669ce4) and Kangri Dataset (f03bd4b0), one save each through the admin form, at 8:53 a.m.
  - Plan: `build_title_fixes.py` writes `out/fix_changes_2026-12-21.json` (same shape as `fix_changes.json`; the
    18 December plan is untouched). `apply_fixes.py` takes `--plan <file>` for it.
  - Before sending, each dataset was read live and matched the plan exactly. Dogri went first as a pilot.
  - After saving, each was read back: form equals what was sent, only the title changed, metadata and files
    unchanged, still PUBLISHED, admin history "Changed Title." Logs: `out/fix_log/<id>.json`; backups:
    `out/fix_backups/<id>.json`.
  - Roll back: `python apply_fixes.py --plan out/fix_changes_2026-12-21.json --rollback <id> --go`.
  - Sheet rows 301 to 303: status "Applied 2026-12-21".
- **Rows 304 to 311 ("To decide") are not sent.** They need the user's decision first, then their go-ahead.

## 12. For later: moving datasets with no organisation to CivicDataLab (notes, 2026-12-21)

Not done, and nothing is planned to run. The question was only whether it can be done.
- **Answer:** yes, through the Django admin form.
- **Code read:** DataSpaceBackend `main` (2026-12-09) and DataSpaceFrontend `main` (2026-12-03).
- **Nothing was read from or sent to the platform.**

**Where the publisher is held**
- The publisher is `Dataset.organization`.
- When it is empty and `Dataset.user` is set, the dataset counts as an individual's (`is_individual_dataset`).
- `user` is the person who created the dataset. It is a separate field and stays as it is.
- Metadata items can't change the publisher, and neither can the GraphQL update inputs: they have no
  organisation field. The admin form is the only route.
- The change form (a plain `ModelAdmin`) has an `organization` dropdown, where CivicDataLab is `1` and empty is
  "---------", plus a `user` dropdown.

**What the save does**
- If the form is sent with the status PUBLISHED, the dataset stays published.
- The pre-save hook re-indexes the dataset in search and clears the search cache.
- The search index's automatic sync re-indexes CivicDataLab's publisher entry, so its dataset count goes up.

**What else changes**
- **Dataset page:** it shows "Organization: CivicDataLab", with its logo and a link to its page, instead of
  "Publisher: <the person>".
- **URLs:** they don't change. A dataset's address comes from its title words and `public_id`, so the
  `/datasets/<id>` links (column J of the CDS sheet) keep working.
- **Permissions:**
  - The person who created the dataset can still edit, publish and unpublish it. Those checks use
    `dataset.user`.
  - CivicDataLab members with the admin, editor or owner role get the same rights.
- **That person's dashboard:** the dataset leaves their own list, which shows only datasets with no
  organisation. It appears in CivicDataLab's dashboard instead. Only 2 of the 11 people already publish under
  CivicDataLab; whether the others are members wasn't checked.
- **That person's public profile:** it still lists the dataset, because the profile lists datasets by creator.
- **Homepage:** the count of individual publishers drops. It is cached for 10 minutes.

**The 58 datasets**
- They are the Metadata tab's "-" rows, which match the 2026-12-18 dump by id.
- Full ids, creators and notes are in `out/publisher_candidates.json`.
- Titles are as last read back.
- They are grouped by who created them, by admin user id; no names are given.

- **User 82, 16 datasets** (Odia language data, contributed by an individual: moving it credits CivicDataLab instead):
  - `be93fd4e` CROP dataset in Odia, Odisha
  - `ea8616df` English-Odia word pairs dictionary, Odisha
  - `5bc5632e` Hindi-Odia language dataset, Odisha
  - `dac6114c` Multilingual Indian sentiment data
  - `84caefe5` Odia language dataset, Odisha
  - `61c3e3b0` Odia monolingual news corpus, Odisha
  - `1daed3d7` Odia news and wiki text, Odisha
  - `d7df85a3` Odia news classification, Odisha
  - `bd187bae` Odia news dataset, Odisha
  - `509d6195` Odia structured dictionary, Odisha
  - `6734a2e0` Odia text dataset, Odisha
  - `241897c7` Odia Wikisource collection, Odisha
  - `61e361a7` odia-arc: title "To decide" (§11)
  - `2cc4b1c5` OdiaNLP machine translation repository, Odisha
  - `9dad8108` Open Odia corpus, Odisha
  - `1f813c4c` OpenSpeaks Voice, Odisha
- **User 63, 11 datasets** (Assamese and North-East language data, contributed by an individual: moving it credits CivicDataLab instead):
  - `86da8970` Assamese language processing datasets, Assam
  - `ba4edec4` Assamese Poem (কবিতা)
  - `9693a4b6` Assamese speech recognition dataset, Assam
  - `e77e272a` Assamese text-to-speech dataset, Assam
  - `3eb1fad4` Assamese Wikimedia corpus, Assam
  - `69f7f41f` CLASSER named entity recognition for Indian languages
  - `df69e9e5` Climate change claims in Bangla, Odia and Assamese
  - `37d070d1` English to Assamese dataset, Assam
  - `231d1338` FiNERVINER, Assam, Manipur and Mizoram
  - `527e7809` Manipuri handwritten character recognition, Manipur
  - `0681f7e5` XL-Sum Dataset: title "To decide" (§11)
- **User 80, 9 datasets** (Himachal language data, contributed by an individual: moving it credits CivicDataLab instead):
  - `2e97e3e2` Dogri-Hindi Parallel Text Corpus
  - `e7adeb48` HimVirasat Mandeali dataset, Himachal Pradesh
  - `38dd6319` Kangri-Hindi Dataset: with f03bd4b0, two Kangri-Hindi datasets by the same person; title "To decide" (§11)
  - `f03bd4b0` Kangri-Hindi Parallel Text Corpus: with 38dd6319, two Kangri-Hindi datasets by the same person
  - `b4cd4bf9` Kinnauri Pahari dataset, Himachal Pradesh
  - `1c1861a1` Mahasuvi Pahari dataset, Himachal Pradesh
  - `8d780994` PahariLi dataset, Himachal Pradesh
  - `5a97eabf` Snow Mountain dataset, Himachal Pradesh
  - `0458f4d3` Takri font dataset, Himachal Pradesh
- **User 26, 7 datasets**:
  - `a3949557` Area affected by district, Punjab (1969 to 2022)
  - `50079941` Budget at a glance, Punjab (2025-26)
  - `7e876e22` Damage to public utilities by district, Punjab (1968 to 2022)
  - `bc43b3ef` Human lives lost by district, Punjab (1968 to 2022)
  - `c3733db2` India's path to global leadership, working paper (April 2025): a NITI Aayog paper; the organisation "Niti Aayog" exists
  - `0c9dabe3` Private houses damaged by district, Punjab (1968 to 2022)
  - `d02df76c` Strategy for New India at 75 (November 2018): a NITI Aayog paper; the organisation "Niti Aayog" exists
- **User 60, 7 datasets** (language data from several states, contributed by an individual: moving it credits CivicDataLab instead):
  - `be323aed` East Tusom dataset, Manipur
  - `5cd8ca93` Indian Sign Language alphabet A to Z pose dataset, India
  - `8bb66216` MLRD-20 Marathi lip reading dataset, Maharashtra
  - `44669ce4` Pali Buddhist Verses
  - `8e553b1d` SpeeD-TB Kokborok dataset, Tripura
  - `512a94f2` SpeeD-TB Meitei dataset, Manipur
  - `7c776a76` TamilCOCO, Tamil Nadu
- **User 43, 3 datasets** (also publishes under CivicDataLab):
  - `8ecb5aa1` Farmer agriculture queries in Assamese, Assam: a CDL hackathon dataset: CivicDataLab fits
  - `a46530cc` Household consumption expenditure, Assam (2023-24): HCES is MoSPI's survey; no MoSPI organisation on the platform
  - `e94a5bbc` National Family Health Survey 5 by district, India (2019-21): NFHS: "Ministry of Health and Family Welfare (MOHFW)" exists, unless CivicDataLab compiled it
- **User 25, 1 dataset**:
  - `ba892c22` Natural calamities, Odisha (2022-23): OSDMA already publishes Odisha disaster data; may belong there
- **User 28, 1 dataset** (also publishes under CivicDataLab):
  - `c8340221` Microsoft PARIKSHA: held: the PARIKSHA pair (§9 item 5); moving it puts both copies of the same file under CivicDataLab
- **User 51, 1 dataset**:
  - `f07c7047` English-Malayalam parallel text corpus: its files are S3 error pages (§9 item 3)
- **User 55, 1 dataset**:
  - `d559e5dc` Asia Pacific health dataset (1999-2023)
- **User 83, 1 dataset**:
  - `fa08be7f` National Family Health Survey 6 fact sheets, India (2023-24): NFHS: "Ministry of Health and Family Welfare (MOHFW)" exists

**Before applying (needs its own go-ahead: rule 3 was set aside only for the metadata corrections)**
1. **Decide which to move, and to which organisation.** Some may fit an existing organisation better: OSDMA,
   Niti Aayog, MOHFW. For the language datasets, moving them changes who gets credit.
2. **Build the plan from each dataset's latest state, not from the 2026-12-18 dump.**
   - That dump was read before that day's saves. 54 of the 58 have changed since: 51 on 2026-12-18 and 3 on
     2026-12-21.
   - For those 54, use the latest plan entry's `after`, and check that its form equals the `live_after` form
     in `fix_log.jsonl`.
   - Set `after.organization` to CivicDataLab (`1`). The form must differ in `organization` only, and must send
     `user` back unchanged.
3. **Give this plan its own backups.** `apply_fixes.py` keeps the first backup of each dataset. So `--rollback`
   would post the form from before the 2026-12-18 and 2026-12-21 fixes, and undo those fixes too.
4. **Send with `--ids`, not `--next`.** `--next` skips any dataset that an earlier plan applied, which is 54 of
   the 58.
