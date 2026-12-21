# cds_bulk_uploader (`cds-bulk`): contributor guide

This repository uploads datasets **we already have** to CivicDataSpace (DataSpace) **for the first time, in
bulk**. A person fills in one Excel workbook, with a row per dataset, file and column. `cds-bulk` checks it and
uploads it as **drafts** in CivicDataLab's organisation. The data team reviews and publishes the drafts, and from
then on maintains each dataset by hand on DataSpace (the user's decision, 2026-12-14). There are no scrapers
here: the uploader is copied from DataSpace-Scrapers (`/media/aak/246AF1266AF0F580/CDL/DataSpace-Scrapers/`).

Read first:

- `README.md`: what users do, and the rules they follow.
- `docs/filling-the-sheet.md`: what goes in each workbook column (the data team's guidelines).
- `docs/metadata-rules.md`: every metadata rule a dataset must meet before upload, from DataSpace-Scrapers, each
  marked blocks, warns or review. Edit the rules there first, then `cds_bulk/rules.py` and the guide.
- `docs/metadata-derivation-methods.md`: nic-metadata-cleaning's own account of how it derives metadata. Its
  methods, adapted for cds-bulk and marked done or new, are the Methods part of `docs/metadata-rules.md`.
- `docs/uploader.md`: how the copied uploader works, and DataSpace's limits (§5).
- `prepared_batches/`: a folder per batch prepared, with the script that builds its workbook and a README of
  its decisions, evidence and uploads. The workbooks stay in `batches/` and the runs in `.runs/`, both ignored.
- `CHANGES-FROM-SOURCE.md`: which files are copied from DataSpace-Scrapers and must stay identical to it.

## Hard rules

1. **Never read `.env`.** It holds a real DataSpace email and password. Don't open, print, grep or copy it. Never
   put credentials, tokens or cookies in code, fixtures, logs or commits. Tests build `Settings(_env_file=None,
   ...)`, and `tests/bulk/conftest.py` points `ENV_FILE` away from the real one. Keep it that way.
2. **Nothing talks to DataSpace without the user's explicit go-ahead,** each time. That covers `upload`,
   `dataspace check` (signs in) and `reference refresh` (a public read). `check`, `preview`, `template`, `scan`,
   `columns` and `status` are offline. `upload` must keep asking for confirmation unless given `--yes`.
3. **Never publish, unpublish or edit a published dataset.** New datasets stay drafts for the data team, who
   maintain them by hand once published. Before sending anything for a dataset it knows, the upload asks
   DataSpace whether it is published and skips it if so (`cds_bulk/flows.py`). `cds_bulk/guard.py` refuses the
   uploader's publish and unpublish mutations outright, for a dataset published in the moment after that check.
   The copied uploader can unpublish, edit and republish (`cds_uploader/mapper.py`); keep both protections.
4. **The Source identifier is `dataspace-bulk/<project>/<key>`** (`source_identifier_prefix` in
   `dataspace/policy.yaml`). Never `dataspace-scrapers/`: the prefix is how each tool recognises its own
   datasets.
5. **One store per `DATASPACE_URL`,** and the reference lists read from that same DataSpace. The store binds
   itself to its URL (`ledger_meta`), and `upload` refuses a `reference.json` that is an example or was read
   elsewhere.
6. **One uploader per organisation at a time, never alongside the scrapers, never from the scraper server.**
   The 1,000 calls/hour budget is per IP address. Crash recovery adopts an untitled "New dataset …" draft, so two
   uploaders could adopt each other's drafts.
7. **Copied code stays identical to the source** (`cds_uploader/`, most of `cds_runner/`, `cds_toolkit/`, their
   tests). If a change is truly needed, make it in the source too where it applies, and record it in
   `CHANGES-FROM-SOURCE.md`.
8. **No git push, and no commit, without asking.** Commit messages are one short, plain line, with no
   co-author or other trailers.

## How it fits together

```text
workbook.xlsx ─ workbook.py (calamine) ─ batch.py (defaults, shapes) ─ rules.py (DataSpace limits, policy, guidelines)
                                                                    └ file_checks.py (exists, type, size, SHA-256, columns)
             └ pipeline.check_workbook ─ specs.py ─ DatasetSpec / FileSpec ─ flows.py ─ cds_uploader (plan, send)
                                                                                     ├ cds_runner.ledger (SQLite store, call log)
                                                                                     ├ adoption.py (find ours on DataSpace)
                                                                                     └ staging.py (files under their upload names)
```

- **`cds_bulk/sheet_schema.py` is the one definition of the workbook.** The template, the reader, the dropdowns
  and the table in `docs/filling-the-sheet.md` all come from it. After changing it, regenerate the docs table
  (`uv run python -m cds_bulk.sheet_schema`). A test fails until you do.
- **Errors block; warnings don't.** Errors are DataSpace's limits and CDL's policy. Warnings are the data team's
  style guidelines. Every problem is reported at once, at its cell (`datasets!H2`).
- **Excel changes values.** It turns `2024-01` into a date and `2024` into `2024.0`. The template formats text
  columns as Text. The reader turns whole-number floats back into text, and rejects dates and fractions in text
  columns (except `date_of_creation`). It never guesses.
- **Files are staged under `<key>_<period>[_<part>].<ext>`** just before upload, because DataSpace keeps the
  uploaded name, and recovery and adoption find resources by it. Only files about to be sent are staged; they
  are re-hashed, then deleted.
- **The store scope is the workbook's `project`** (`LedgerUploadStore(conn, project, {})`): the store's rows
  are keyed by (project, key), so two workbooks may reuse a key only under different projects.
- **A refused sign-in stops the whole upload** (`UploadOutcome.stopped`). Keycloak gets a refused password
  only once per run (`KeycloakSession`); repeated runs still count against the account. Any other failure stops
  only its dataset.
- **No second copy of a dataset already on DataSpace.** Adoption reads the organisation once, with titles
  (`cds_bulk/adoption.py` has its own listing query: the copied one has no `title`). A new dataset whose title
  (case and spacing aside) the organisation already has, whoever made it, is held back. Two datasets in one
  workbook with the same title are an error.

## Commands

```sh
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

`uv` may not be on `PATH` on the maintainer's machine. If it isn't, use the project's `.venv/bin/python -m
pytest`, `.venv/bin/ruff` and `.venv/bin/mypy`. Tests run with sockets blocked (`pytest-socket`). Write new tests
in the style of `tests/bulk/`: build a workbook with `tests/bulk/helpers.Batch`, and upload against
`tests/uploader/fake_dataspace.FakeDataSpace`.

## State as of 2026-12-14

- **Built and tested offline:** every command in `README.md`, and 381 passing tests. These include the 180
  copied uploader tests, the copied store tests (a crash at every step), and a full upload against the fake
  DataSpace covering:
  - drafts on the first run, and nothing sent on the second;
  - new versions when a draft's file changes, and an update when a draft's metadata changes;
  - a published dataset left untouched (metadata, new files, changed files, published mid-upload);
  - a dataset whose title the organisation already has, held back;
  - adoption after the store is lost;
  - a crash at each of the 27 calls of a first run.
- **Each upload logs itself** to `upload.log` in its run folder (`cds_bulk/run_log.py`, 2026-12-21): the plan,
  the confirmation, every log line (each DataSpace call), each dataset's result and how the run ended. It must
  never hold the account or a secret.
- **Signing in:** the password grant is refused ("Invalid client or Invalid client credentials"): CDL's
  `dataspace` Keycloak client needs a secret we don't have. Until CDL provides it, sign in with
  `KEYCLOAK_ACCESS_TOKEN`, a token copied from the browser (`cds_bulk/browser_sign_in.py`, 2026-12-15). Never put
  it in `KEYCLOAK_CLIENT_SECRET`.
- **First live run, 2026-12-21, dev:** `upload batches/hmis-state-level.xlsx` signed in with a browser token
  and read the organisation's datasets. DataSpace then refused every `addDataset` with "You don't have
  permission to create a dataset", so nothing was created. The account needs a role in `civicdatalab` on dev
  that can create datasets.
- **Production works, 2026-12-21:** the same workbook made 4 drafts on prod in 48 calls, with no errors.
  - Prod's API is `https://api.datakeep.civicdays.in`. `civicdataspace.in`'s own scripts call its
    `/api/graphql`. `api.civicdataspace.in` does not exist, and `https://civicdataspace.in` is only the
    website.
  - Prod's store is `.runs/prod/ledger.db`; `.runs/ledger.db` is bound to dev.
  - `dataspace/reference.json` is now prod's lists. Dev's copy is `.runs/reference-dev-2026-12-21.json`.

## Still to do, with the user present

1. **First live run on the dev DataSpace** (`https://dev.api.civicdataspace.in`), with the user's go-ahead at each
   step:
   1. `reference refresh`, then `dataspace check`;
   2. `upload examples/example-batch.xlsx`, expecting two drafts;
   3. upload again, expecting 0 calls;
   4. change a title and upload, expecting an update while it stays a draft; then publish one on the website,
      change it again, and expect "left as it is" with nothing sent;
   5. move `.runs/ledger.db` aside and upload, expecting adoption with no new datasets.

   Dev may have rate limiting off, so this run proves nothing about pacing.
2. **Before production:**
   - the production `DATASPACE_URL`, and `reference refresh` from it;
   - agree with the scrapers' maintainer when each tool uploads;
   - ask the DataSpace team for the production upload size limit, and whether the uploading IP can go on
     `RATE_LIMIT_WHITELIST_IPS`.
3. **Later, if needed:** a richer progress report for multi-day batches.
