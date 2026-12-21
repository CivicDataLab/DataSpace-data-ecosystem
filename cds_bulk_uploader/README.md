# cds-bulk: upload datasets to CivicDataSpace in bulk

`cds-bulk` puts tables you already have onto [CivicDataSpace](https://civicdataspace.in) (DataSpace) for the
first time, in bulk, as **drafts** in CivicDataLab's organisation.

You describe the datasets in one Excel workbook:

- a row for each dataset;
- a row for each file;
- a row for each column.

`cds-bulk` checks everything against DataSpace's rules and the data team's guidelines. It shows you exactly what
DataSpace will receive, then uploads it. The data team checks each draft on DataSpace and publishes it.

`cds-bulk` never publishes or unpublishes anything. Once the data team publishes a dataset, they maintain it by
hand on DataSpace, and `cds-bulk` never changes it again.

It reuses the uploader from [DataSpace-Scrapers](https://github.com/CivicDataLab/DataSpace-Scrapers), so uploads are paced under DataSpace's
hourly limit, survive crashes, and are never sent twice.

## What you need

- **macOS, Linux, or Windows with WSL.** Native Windows isn't supported: the upload lock and the file checks
  need a Unix system.
- **[uv](https://docs.astral.sh/uv/)**. It installs Python 3.12 and everything else.
- **libmagic**, which the file checks use to see what a file really is:
  - Ubuntu, Debian and WSL: `sudo apt install libmagic1`
  - macOS: `brew install libmagic`
- **A DataSpace account** that signs in with an email and password. Google sign-in and two-step verification
  won't work, except with a browser token (below). The account must be a member of CivicDataLab's organisation, allowed to add datasets. Ask the
  organisation's admin.

## Set up (once)

```sh
git clone https://github.com/CivicDataLab/DataSpace-data-ecosystem.git
cd DataSpace-data-ecosystem/cds_bulk_uploader
uv sync
cp .env.example .env            # then put your DataSpace email and password in .env
uv run cds-bulk reference refresh   # DataSpace's sectors, geographies and licences (no sign-in)
uv run cds-bulk dataspace check     # signs in and checks you may upload to CivicDataLab
```

`.env` holds your password. It is git-ignored: never commit it, share it or paste it anywhere.

### Signing in with a browser token

Until CDL provides the Keycloak client's secret, the password sign-in is refused ("Invalid client or Invalid
client credentials"). Sign in with a token from your browser instead:

1. Sign in on the DataSpace website, then open `/api/auth/session` on the same site.
2. Copy the value of `access_token` (without the quotes) into `.env` as `KEYCLOAK_ACCESS_TOKEN=...`.
3. Run the command straight away. The token lives only minutes, but the first sign-in trades it for DataSpace's
   own tokens, which renew themselves for about a day.

When `KEYCLOAK_ACCESS_TOKEN` is set, it is used and the password is not. If the token has expired, or the run
lasts past a day, the upload stops and asks for a fresh one: copy it again and rerun, and it resumes. The token
is as good as your password while it lives: never share it, and remove it from `.env` when you're done.

`.env.example` points at the **development** DataSpace. Do your first uploads there, and switch `DATASPACE_URL`
to production when a batch is ready. After switching, run `reference refresh` again: the ids differ between
DataSpaces, and `upload` refuses a reference read from another one.

## Upload a batch

```sh
uv run cds-bulk template batches/kerala-rain.xlsx    # 1. a blank workbook (batches/ is git-ignored)
#                                                      2. fill in the batch and datasets sheets
uv run cds-bulk scan batches/kerala-rain.xlsx        # 3. list each dataset folder's files, with periods
uv run cds-bulk columns batches/kerala-rain.xlsx     # 4. list the files' columns; describe each one
uv run cds-bulk check batches/kerala-rain.xlsx       # 5. every problem, at its cell
uv run cds-bulk preview batches/kerala-rain.xlsx     # 6. exactly what DataSpace will receive
uv run cds-bulk upload batches/kerala-rain.xlsx      # 7. send it, as drafts, after you confirm
uv run cds-bulk status batches/kerala-rain.xlsx      #    what is on DataSpace so far
```

- **[docs/filling-the-sheet.md](docs/filling-the-sheet.md)** says what to write in every column: titles,
  summaries, periods, tags, licences, column descriptions. Read it before filling in your first workbook.
- **[examples/example-batch.xlsx](examples/example-batch.xlsx)** is a filled-in workbook with two made-up
  datasets, to copy from. `uv run python examples/make_example.py` rebuilds it.
- **Errors (✗) stop the upload; warnings (!) don't.** Errors are DataSpace's limits and CDL's policy. Warnings
  are the data team's guidelines, and the data team reads the drafts.
- **`preview` and `upload` write a run folder** at `.runs/<project>/<date-time>/`. It holds `preview.md` (what
  each dataset will look like), `dataspace-ops.json` (every call), and after an upload `results.csv` (each
  dataset's DataSpace id and status, and why any failed) and `upload.log` (the run's log, timed: the plan,
  whether it was confirmed, every DataSpace call, sign-in and pause, each dataset's result, and how the run
  ended; no account or secret).
- **Only `upload`, `dataspace check` and `reference refresh` talk to DataSpace.** `upload` always shows the
  account, the organisation, the number of files and the time it will take, and asks before sending.
  `--only <key>` uploads only some datasets.

## What happens when you upload

- **New datasets arrive as drafts** in CivicDataLab's organisation, with their files, column descriptions and
  data dictionary. Tell the data team. They review each draft on DataSpace and publish it there.
- **A dataset DataSpace already has under the same title is not created again.** Before creating anything, the
  upload reads the titles in CivicDataLab's organisation, whoever made those datasets. A clash is held back and
  named in `results.csv`. Take the row out of the workbook if it's the same data, or give it its own title.
- **Run the same upload again to finish the job.** Each run sends only what is still missing:
  - **Stopping is safe.** After Ctrl-C, a crash or a lost connection, the next run carries on where it stopped,
    without making duplicates.
  - **A dataset that fails doesn't stop the others.** The summary and `results.csv` say why it failed. Fix it and
    upload again.
  - **While a dataset is still a draft,** a re-run also sends what you changed in the workbook or the files. Use
    it to fix a draft before the data team reviews it.
- **A published dataset is the data team's.** The upload asks DataSpace whether a dataset is published before
  sending anything for it. If it is, nothing is sent: no metadata, no files, no new versions. The summary says
  "left as it is". Changes after publication are made by hand on DataSpace.
- **A refused password or browser token stops the whole upload at once.** Each is sent only once per run. Fix `.env` and
  check it with `cds-bulk dataspace check` before running again: repeated wrong passwords can lock your account.
- **A file over 50 MB is held.** The rest of its dataset uploads, and you upload that file by hand on DataSpace's
  website.
- **It takes a while for big batches.** DataSpace allows 1,000 calls an hour from one network address, and
  `cds-bulk` stays under 900. A new dataset with one table costs about 11 calls, so a big batch uploads at about
  80 datasets an hour. `preview` gives the estimate. Leave it running; it pauses by itself when it must.

## Rules everyone must follow

1. **One uploader per organisation at a time.** Agree in the team channel before uploading. Never upload while
   the scraper server is uploading. Crash recovery could otherwise adopt someone else's half-made draft.
2. **One bulk upload per office network at a time.** The hourly limit counts every call from one network
   address, so two people on the same network share it.
3. **Never from the scraper server.** It has its own hourly budget to keep.
4. **People publish, after review.** `cds-bulk` never publishes or unpublishes, and never edits a published
   dataset.
5. **Keep your store.** `.runs/ledger.db` records what your machine put on DataSpace. If it's lost, the next
   upload finds your datasets on DataSpace by their Source identifier and carries on, but it re-sends their
   metadata once. Keep one store per DataSpace.
6. **Never change a dataset's `key` or the batch's `project`** after uploading. They are the dataset's identity
   on DataSpace (`dataspace-bulk/<project>/<key>`). A changed one makes a new dataset.
7. **Never commit data or `.env`.** `.gitignore` keeps out `.env`, `.runs/` and `batches/`.

## Settings

All are in `.env` (see `.env.example`):

| Setting | What it is |
| --- | --- |
| `DATASPACE_URL` | DataSpace's API address, not its website |
| `KEYCLOAK_URL`, `KEYCLOAK_REALM`, `KEYCLOAK_CLIENT_ID` | CDL's sign-in service: `https://auth.civicdatalab.in`, `DataSpace`, `dataspace` |
| `DATASPACE_USERNAME`, `DATASPACE_PASSWORD` | Your DataSpace account |
| `KEYCLOAK_ACCESS_TOKEN` | Instead of the password: a token copied from your browser (see above) |
| `CDS_LEDGER_PATH`, `CDS_RUNS_DIR` | Where the store and the run folders go (default `.runs/`) |
| `DATASPACE_POSTS_PER_HOUR` | Calls an hour to stay under (default 900) |
| `DATASPACE_MAX_UPLOAD_MB` | Files over this are held (default 50) |

The organisation (`civicdatalab`) and the data team's rules (sector, tag and metadata requirements) are in
`dataspace/policy.yaml`, which the data team owns.

## For developers

```sh
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

The tests never touch the network or `.env`. CI doesn't run them yet: the repository's workflows run only `audits/cds-audit`'s tests.

| Where | What |
| --- | --- |
| `cds_bulk/` | This tool: the workbook (`sheet_schema.py` is the one definition of its columns), rules, file checks, specs, adoption, upload flow, CLI |
| `cds_uploader/` | The uploader, copied unchanged from DataSpace-Scrapers. [docs/uploader.md](docs/uploader.md) explains it |
| `cds_runner/`, `cds_toolkit/` | The parts of the scrapers' runner this tool reuses: the SQLite store, reference lists, file checks, periods |
| `dataspace/` | `reference.json` (DataSpace's lists) and `policy.yaml` (CDL's rules) |
| `tests/bulk/` | This tool's tests, including a full upload against an in-memory DataSpace |

Code copied from DataSpace-Scrapers stays identical to it, so fixes can flow both ways.
[CHANGES-FROM-SOURCE.md](CHANGES-FROM-SOURCE.md) lists what was copied and what had to change.
