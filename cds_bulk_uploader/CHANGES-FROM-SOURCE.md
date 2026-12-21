# Code copied from DataSpace-Scrapers

This repository reuses DataSpace-Scrapers' uploader instead of forking it. The files below were copied from
that repository at branch `scraper/caaqms-hourly`, commit `4061522` (2026-12-08). Keep them identical to the
source, so that fixes can flow both ways. When a copied file has to change here, change the source too if the
change applies there, and record it below.

To check what differs, run this from this repository's root, with the source checked out beside it:

```sh
SRC=../DataSpace-Scrapers
for f in $(find cds_uploader cds_toolkit cds_runner tests/uploader tests/helpers tests/toolkit tests/runner \
             tests/fixtures dataspace -type f -not -path '*/__pycache__/*'); do
  [ -f "$SRC/$f" ] && ! cmp -s "$f" "$SRC/$f" && echo "differs: $f"
done
```

## Copied unchanged

| Here | What it is |
| --- | --- |
| `cds_uploader/` (all) | The uploader: specs, planning, GraphQL client, Keycloak sign-in, pacing, recovery, preview |
| `cds_toolkit/periods.py`, `cds_toolkit/known.py` | Canonical periods; the `KnownFile` type the store uses |
| `cds_runner/ledger/{__init__,connection,dataspace,meta,times}.py` | The SQLite store (`LedgerUploadStore`, `LedgerCallLog`) and its binding to one `DATASPACE_URL` |
| `cds_runner/reference.py`, `cds_runner/reference_fetch.py` | DataSpace's lists (sectors, geographies, metadata items, licences, tags) and how they are read |
| `cds_runner/metadata_values.py` | Checks a metadata item's value against its type (URL, date…) |
| `cds_runner/upload_lock.py` | One upload at a time on a machine (`fcntl`) |
| `cds_runner/checks/{__init__,file_type,content,archives,thresholds}.py` | File checks: extension, content type, HTML error pages, archives, empty tables |
| `dataspace/reference.json` | DataSpace's lists, read from production (`https://api.datakeep.civicdays.in`) on 2026-12-21 |
| `tests/uploader/`, `tests/helpers/`, `tests/toolkit/` | The uploader's tests and their fake DataSpace |
| `tests/runner/ledger/{__init__,conftest,test_upload_store,test_meta}.py`, `tests/runner/test_reference_fetch.py` | The store's tests (a crash replayed at every step), and the reference reader's |
| `tests/fixtures/dataspace/` | The example reference lists the tests are written against |
| `LICENSE` | Now the root of DataSpace-data-ecosystem's (the same AGPL v3), so there is no copy here |

## Copied with changes

| Here | Change | Why |
| --- | --- | --- |
| `cds_toolkit/__init__.py` | Exports only `Period` and `PeriodError` | The rest of the scrapers' toolkit (`Context`, `Output`, fetching) isn't here |
| `cds_runner/__init__.py` | Docstring only | Describes what of the runner is here |
| `cds_runner/columns.py` | Only `read_columns` and what it needs. `MAX_PARSE_BYTES` and `CSV_SNIFF_BYTES` are copied in from `checks/thresholds.py`. The comparison with `metadata.yaml`, `column_text` and `NOT_EXPLAINED` are dropped | They depend on `cds_runner.models`. `cds_bulk/columns.py` and `cds_bulk/file_checks.py` do the same for the workbook |
| `cds_runner/checks/verdicts.py` | Removed `write_run_verdict`, `read_run_verdict` and their imports (`json`, `run_folder`). Imports re-sorted by ruff | They write the scrapers' run folders |
| `cds_runner/dictionary.py` | `ColumnConfig` is a local `Protocol` with the same attributes, instead of an import from `cds_runner.models` | The workbook's column rows (`cds_bulk.batch.ColumnRow`) are passed in instead of `metadata.yaml`'s |
| `.env.example` | Rewritten for this tool: the same variable names, without the scrapers' server settings (CDS_LEDGER_PATH and CDS_RUNS_DIR are kept, for local use) | Most of the source's settings are for the scraper server |
| `dataspace/policy.yaml` | Comments rewritten for this tool. Adds `source_identifier_prefix: dataspace-bulk` | Each tool recognises its own datasets on DataSpace by the prefix of their `Source identifier`. Keep the rules themselves (organisation, sector and tag counts, required metadata) in step with the source |

## Written here, from the source's rules

These follow the source's modules but are written for the workbook, because the originals depend on the
scrapers' models (`ResolvedDataset`, `Policy`, run folders):

| Here | Follows |
| --- | --- |
| `cds_bulk/description.py` | `cds_runner/description.py`, with the same content but as paragraphs only: the details and caveats are sentences, not lists, and the headings are bold lead-ins (the user's decision, 2026-12-21) |
| `cds_bulk/rules.py` | `cds_runner/metadata_rules.py` |
| `cds_bulk/specs.py` | `cds_runner/dataset_specs.py` |
| `cds_bulk/adoption.py` | `cds_runner/adoption.py` and the pure parts of `cds_runner/rebuild.py`. Its listing is `cds_uploader/listing.py` with `title` added to the query, to hold back a new dataset whose title DataSpace already has |
| `cds_bulk/connection.py` | `cds_runner/dataspace_connection.py` |
| `cds_bulk/flows.py` | `cds_runner/flows/upload.py` |
| `cds_bulk/settings.py`, `cds_bulk/policy.py` | `cds_runner/config.py` |
| `docs/filling-the-sheet.md` | `harness/rules/metadata-style.md` |

## Added here, with no counterpart in the source

| Here | What it is | Why |
| --- | --- | --- |
| `cds_bulk/browser_sign_in.py` (`BrowserTokenAuth`), the `KEYCLOAK_ACCESS_TOKEN` setting in `cds_bulk/settings.py`, its use in `cds_bulk/connection.py` and `.env.example` (2026-12-15) | Signs in with a Keycloak access token copied from the browser (`/api/auth/session`): it exchanges it once at `/api/auth/keycloak/login/`, then renews with DataSpace's own refresh token at `/api/auth/token/refresh/` | CDL's `dataspace` Keycloak client needs a secret we don't have, so the password grant fails with "Invalid client or Invalid client credentials". The password sign-in is kept for when CDL provides the secret |

`BrowserTokenAuth` subclasses the copied `cds_uploader.auth.DataSpaceAuth` (overriding `_sign_in`) and imports
its `_claims`, `json_field` and `post_for_sign_in`, so `cds_uploader/` itself is unchanged and stays identical to
the source. If the source renames those, this module has to follow. The scrapers sign in from a server with a
password, so the source doesn't need this unless it hits the same refusal.
