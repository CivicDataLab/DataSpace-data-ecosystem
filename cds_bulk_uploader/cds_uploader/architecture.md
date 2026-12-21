# cds_uploader — DataSpace's GraphQL, exactly

## Overview

`cds_uploader` turns what a scraper produced into calls to DataSpace's GraphQL API at `/api/graphql`,
DataSpace's only write path (the published `dataspace-sdk` cannot upload or publish). It deals only in
DataSpace ids and values: the runner hands it one `DatasetSpec` per dataset (metadata.yaml with every
name already turned into an id, plus the source identifier, what DataSpace shows beside each column and the
data dictionaries) and one `FileSpec` per checked file, and it reads and writes what DataSpace already has
through an `UploadStore` (the runner's ledger on the server).

It **never publishes a new dataset**: it creates it as a draft, fills it and uploads its files, and a
person checks it on DataSpace and publishes it there. Once a person has published a dataset, later updates
keep it public (DataSpace edits only drafts, so a metadata change unpublishes, edits and publishes again).

It acts as **one person's own DataSpace account**, from their email and password — on the server the Chief Data
Officer's; there is no service account. Anyone with a CivicDataLab account can use it with their own.

The code defaults to **dry-run mode**: the same planner builds the calls and they are written to
`dataspace-ops.json` instead of being sent. The server runs live (`DATASPACE_LIVE=true`), and `cds upload`
always sends; setting `DATASPACE_LIVE=false` on the server pauses uploads from the next run
(`docs/runbook.md`). The pull-request preview, the dry run and the live upload are built by the same mapper,
so what reviewers read is what DataSpace receives.

Written against DataSpaceBackend's `main` branch (schema files under `api/schema/`, read 2026-10-07).

## Submodule map

| Module | What it does | Used by |
| --- | --- | --- |
| `auth.py` | A Keycloak token for the CDO → DataSpace token, renewed before expiry | `graphql.py` |
| `keycloak.py` | `KeycloakSession`: Keycloak tokens from the account's email and password, renewed while the session lives | runner's connection |
| `membership.py` | `is_member`: does the signed-in account belong to an organisation | `cds dataspace check` |
| `graphql.py` | `DataSpaceClient.call`: one operation, auth and organisation headers, multipart upload, retry rules | everything that talks to DataSpace |
| `specs.py` / `state.py` | What a dataset should be (`DatasetSpec`, `FileSpec`, `ColumnSpec`, `DictionarySpec`) / what DataSpace has (`DatasetState`, with each resource's column fingerprint and the dictionaries by file name) | mapper, sync |
| `documents.py` | The exact GraphQL mutation documents | `operations.py` |
| `operations.py` | One planned call, with `Ref` placeholders for ids not known yet | mapper, dry run, steps |
| `mapper.py` | `plan_dataset`: the ordered calls for one dataset (pure) | preview, dry run, sync |
| `dryrun.py` | Writes planned calls as JSON | runner's upload flow, `cds run`, `cds preview` |
| `preview.py` | The markdown preview for pull requests and reports | runner |
| `store.py` | `UploadStore` protocol (+ in-memory version for tests) | sync, steps, recovery |
| `pacing.py` | `UploadPacer`: hourly POST budget, 1.1 s between new datasets | sync, client |
| `recovery.py` | Adopts what a crash left half-created | sync |
| `status.py` | `dataset_is_published`: asks DataSpace whether a person has published a dataset | sync |
| `steps.py` | `send_operation`: one call, its result written to the store | sync |
| `sync.py` | `upload_dataset`: recover → plan → send, for one dataset | runner's upload flow |
| `responses.py` / `queries.py` / `listing.py` | Reading DataSpace's answers; recovery queries and the organisation listing | recovery, the runner's adoption, ledger rebuild and progress report |

---

## Submodule: signing in (`auth.py`, `keycloak.py`)

DataSpace has no API keys for people. Its login accepts any Keycloak token from CDL's realm that Keycloak says is
active, so the uploader signs in as a person, the way DataSpace's own SDK does: with their email and password
(`DATASPACE_USERNAME`, `DATASPACE_PASSWORD`) through a Keycloak client that allows it (CDL's `dataspace` client
in the `DataSpace` realm).

### Flow (English)
1. Get a Keycloak access token (`KeycloakSession.access_token`): renew with the refresh token while Keycloak's
   session lives; when it has ended (CDL's idle and maximum limits), sign in with the password again. The
   refresh token stays in memory for the life of the process.
2. Exchange it at `POST /api/auth/keycloak/login/` for a DataSpace token.
3. Reuse the DataSpace token until a minute before its `exp` (five minutes when it has none), or until a 401.

`cds dataspace check` (`cds_runner/flows/dataspace_check.py`) signs in and asks DataSpace whether the account
belongs to the organisation in `policy.yaml`, before anyone relies on it.

The account's Keycloak token must carry an email (the client keeps the `email` scope as a default), or
DataSpace cannot find the account; the error says so and repeats DataSpace's own text. `DATASPACE_URL` must be
the address of DataSpace's API, not its website (the maintainer gives engineers the URL): the website answers
the login with a redirect, and the error says that instead. The login path is exempt from DataSpace's rate limit.

### Failure modes
- Wrong email or password, an account that can't sign in (disabled, unfinished set-up), a client that doesn't
  allow passwords, or an unknown client or secret: a `SignInError` naming the setting to check, with
  Keycloak's own reason. That process never sends the refused password again, so a run with many datasets costs
  one failed attempt, not one per dataset. In a job it fails each dataset like any refusal; the next run
  resumes.
- Keycloak unreachable or answering 5xx: a `SignInError` with the status; the next sign-in tries again.
- An account that signs in only with Google or with two-step verification has no password to send; it can't be
  used.

## Submodule: the client (`graphql.py`)

### What it retries
- Never reached DataSpace (connection refused, DNS, connect timeout) or turned away before running (429,
  503): always retried — 3 times, waiting 2, 4, 8 s, or Retry-After up to 5 minutes.
- Read timeout, 502, 504 or other 5xx: retried for repeatable calls only. For a create (`addDataset`,
  `createFileResources`) it raises `UnsureWriteError` instead: DataSpace may have done the work, and
  recovery looks before creating again.
- GraphQL `errors`, `success: false`, or an OperationInfo with messages: `DataSpaceRefusedError`, never
  retried.
- 401: sign in again once.

`before_post` runs before every POST: DataSpace counts reads too (1,000 POSTs an hour per IP).

---

## Submodule: the mapper (`mapper.py`)

### Flow (English) — the calls for each case
| Case | Calls, in order |
| --- | --- |
| New dataset (has files) | `addDataset`; `updateDataset` (title, description, tags, licence, access); `addUpdateDatasetMetadata` (all metadata incl. source identifier, sectors, geographies, licence, access); per file `createFileResources` then `updateFileResource` (name, description, previewEnabled). Left as a draft for a person to publish |
| New period | `createFileResources`, `updateFileResource` (these need a draft, like a metadata change, only when `DATASPACE_UNPUBLISH_FOR_RESOURCE_CHANGES` is set) |
| New file in a period | `updateFileResource` with the file; DataSpace keeps the old version |
| Same file | nothing |
| Metadata change | `updateDataset`, `addUpdateDatasetMetadata`, renames (DataSpace edits only drafts). A published dataset is wrapped in `unPublishDataset` … `publishDataset`; a draft stays a draft |
| Column descriptions | `updateFileResourceSchema` after every new or replaced CSV, XLS, XLSX or JSON file, and for a known one whose descriptions changed. The column table's row ids are read first (`resourceById { schema }`): DataSpace builds the table itself and gives it new ids whenever it rebuilds it. Each column keeps the format DataSpace gave it (BOOLEAN, which it does not take back, is sent as STRING). A resource edit: a published dataset stays published |
| Data dictionaries | new → `createFileResources` (the CSV written to a temporary file), `updateFileResource` (name "Data dictionary…", preview on), `updateFileResourceSchema` (its own columns); changed → `updateFileResource` with the new file; no longer wanted (the columns' stretches changed) → `deleteFileResource`. Kept apart from the period resources, by file name |

Rules: licence and access in both dataset updates and `previewEnabled` in every resource update (DataSpace
resets what is left out); the full metadata list every time (DataSpace replaces it whole); one file per call;
files over the upload limit (50 MB) held for a person; never create or publish a dataset with no resources;
never publish a dataset a person has not published — only one the uploader took back to draft to edit, which
is published again even after a crash. A resource whose fingerprint is unknown (after a ledger rebuild) counts
as unchanged when its size matches. The plan says when its edits need a draft (`needs_draft`), so the caller
can ask DataSpace first.

---

## Submodule: sending with resume (`sync.py`, `steps.py`, `recovery.py`)

### Flow (English)
1. **Recover:** if the store says a dataset's creation started but no id was saved, look among the
   organisation's newest drafts for an untitled ("New dataset …") one that no scraper has claimed: one → adopt
   it; none → create again; several → stop and ask a person. If a resource or dictionary upload started but no
   id was saved, look in the dataset for an unclaimed resource still named after our file: one → adopt (it is
   named on the next plan); none → upload again.
2. **Plan** against the store's state (`plan_dataset`).
3. **Ask DataSpace** (`getDataset`), when the edits need a draft, whether a person has published the dataset
   since — the ledger cannot know — save the answer and plan again.
4. **Note** unchanged files and held files.
5. **Send** each call (`send_operation`), writing its result to the store before the next: the new dataset
   id; the metadata fingerprint after `addUpdateDatasetMetadata`; each resource's and dictionary's id,
   fingerprint and name; the fingerprint of the column descriptions sent to a resource; a "publish again" note
   before `unPublishDataset`, then draft; published after `publishDataset`, which clears the note.

### Failure modes & reruns
- A crash at any step: the next attempt resumes from the last saved step and creates nothing twice. Tested
  by failing each of the 7 calls of a new dataset before DataSpace acts, after it acted, and with an unclear
  timeout (21 cases), against an in-memory DataSpace and against the real SQLite ledger reopened between
  attempts.
- A refusal, outage or unclear create stops that dataset; the runner records it, marks its unsent files
  `failed`, and continues with the scraper's other datasets.
- Running it again after a complete upload sends nothing.
- A crash while editing a dataset a person published (at the status read, the unpublish, either edit or the
  publish, before or after DataSpace acts): the "publish again" note makes the next attempt finish the edit
  and publish it again. A refused edit leaves it a draft until a later run's edit succeeds; a dataset a person
  unpublishes stays unpublished. A dataset deleted on DataSpace is a refusal for that dataset.
- `updateFileResource` with a new file is not retried after an unclear failure (it would add a version each
  time); the dataset fails for this run and the next run sends the file once more.
- Describing columns is safe to repeat: the fingerprint is saved only after DataSpace accepts it, and it is
  saved even when DataSpace built no column table (it could not read the file), so such a file is not tried
  again until it or its descriptions change. A dictionary DataSpace refuses to delete because an interrupted
  attempt already deleted it (its dataset no longer lists it) is forgotten.

### Politeness & cost
`UploadPacer` keeps all uploads on the server under `DATASPACE_POSTS_PER_HOUR` (900) POSTs per rolling hour
(the status read before an edit that needs a draft is one more) and 1.1 s between new datasets (two datasets created in the same second get the same slug on `main`). The
record lives in the ledger, and the runner's upload lock lets one upload run at a time on each machine. `cds
progress` and `cds ledger rebuild` read through the same record without the lock, so after every wait the pacer
checks the budget again before it sends. The organisation listing (`listing.py`) reads oldest dataset first,
lists a dataset seen on two pages once, and raises `ListingTooLongError` (a kind of
`DataSpaceUnavailableError`, so adoption holds its datasets back) past 1,000 pages rather than return part of
the organisation. A new
resource is two calls; describing a table's columns adds two more per CSV, XLS, XLSX or JSON resource (reading
its column ids, then the update), and each dataset's dictionary about four more, once. At 900 an hour, 100,000
new table files take about 19 days of nonstop uploading — the server's IP needs DataSpace's rate-limit
exemption.

### Security
The server can do on DataSpace (and in other CDL apps on the same Keycloak) whatever the CDO's account can; the
organisation header limits uploads to CivicDataLab's. Their password lives in `/etc/cds/env`, readable by root
and the runner only, so scrapers never read it; on a laptop, in the gitignored `.env`. If it leaks, the only fix
is changing the password. The password, the client secret (if any) and tokens never appear in logs or errors,
or in a printed `Credentials` or `KeycloakClient`; logs carry the operation name, status, attempt
and timing — never variables or file contents. Files are uploaded from the run folder by path; nothing is
read into memory beyond httpx's streaming.

## Data contract
In: `DatasetSpec`s (DataSpace ids and values, built by the runner from metadata.yaml and the reference snapshot),
`FileSpec`s (checked files with fingerprint, size, format), and an `UploadStore`. Out: GraphQL calls to
`DATASPACE_URL/api/graphql` with the `organization` header, and every step's result written to the store. The
dry run writes `describe_operations` JSON (mutation, purpose, variables with `<id of …>` placeholders, file name,
size and fingerprint, and a dictionary's full CSV; a column description call shows the descriptions by column
name, since DataSpace's row ids are read only when it is sent).

## Catalog & storage
n/a — the uploader keeps no storage of its own; the runner's ledger implements `UploadStore` and `CallLog`
(`cds_runner/ledger/dataspace.py`, described in `cds_runner/architecture.md`).

## CivicDataSpace contract
This is the contract. Everything goes to CivicDataLab's organisation (`dataspace/policy.yaml`); new datasets stay
drafts until a person publishes them in DataSpace's interface. Column descriptions go into the column table
DataSpace builds for every CSV, XLS, XLSX and JSON resource (shown as plain text on the dataset page, at most
1,000 characters each). Dataset descriptions are the HTML DataSpace's editor stores (at most 1,000 characters,
shown unsanitised, so the runner escapes everything). It relies on a Keycloak client that allows password
sign-in and on the CDO's membership of CivicDataLab (with a role that may add, unpublish and publish datasets),
both in place. Still to settle with DataSpace's team: the IP exemption, whether published datasets accept
resource changes (the unpublish flag), and the production upload limit and proxy timeout. The "Source
identifier" dataset metadata item is in place: DataSpaceBackend's migration 0054 creates it switched on, and the
DataSpace in `DATASPACE_URL` lists it.

## Tests

#### Layer 1 — Catalog & storage helpers
`tests/runner/ledger/test_upload_store.py`: the ledger-backed store resumes a crash at every step after the
database is reopened; a dataset taken down to edit is published again after a crash at each edit step; a ledger
from before drafts keeps its datasets with nothing to republish; the pacing record is shared through the ledger.

#### Layer 2 — Pure helpers on real files
- `test_auth.py`: the token exchange; renewal a minute before expiry; a fresh Keycloak token per sign-in;
  refusals name the step, never a token.
- `test_keycloak.py`: the password sign-in's request; renewal while the session lives and a new sign-in when it
  ends; a refused password names the settings and Keycloak's reason, never the password, and is not sent twice;
  a client that doesn't allow passwords names the admin setting; a confidential client sends its secret; an
  outage is tried again; secrets never print.
- `test_graphql.py`: headers; retry and backoff; a create that may have landed is never repeated; 429 honours
  Retry-After; one re-sign-in on 401; GraphQL errors are refusals; the multipart upload shape; pacing per POST.
- `test_mapper.py`: snapshot tests for new dataset (left a draft), new period, changed file, unchanged file and
  metadata-only change; a draft's edits keep it a draft; only a dataset taken down to edit is published again;
  licence/access/preview always sent; the full metadata list; held files; never an empty dataset.
- `test_preview.py`: the preview's tables and wording, and the draft note on new datasets.
- `test_pacing.py`: two pacers sharing one call log never go over the hourly budget (the second re-checks after
  its wait); a pacer under budget never waits.
- `test_listing.py`: the listing asks for the oldest datasets first; a dataset on two pages is listed once;
  reaching the page limit raises, and counts as DataSpace unreadable.

#### Layer 3 — Flow tests
`test_columns_and_dictionaries.py`: the planned calls for columns and dictionaries (a snapshot), column text
changes sent without unpublishing, a replaced file described again, a changed dictionary replaced and an unwanted
one deleted; against the in-memory DataSpace, the descriptions and the dictionary arrive once, a second upload
sends nothing, a crash at each of 12 steps × 3 ways resumes without a duplicate, a BOOLEAN column is sent as
text, and a dictionary already deleted is forgotten.
`test_sync.py`: a complete new dataset, left a draft; a crash at each of 7 steps × 3 ways resumes without a
duplicate; a second upload sends nothing; a changed file becomes a new version; a metadata change edits a draft
and leaves it a draft, and asks DataSpace, unpublishes, edits and republishes a dataset a person published; a
crash at each of those 5 steps still ends published; two orphan drafts stop for a person; pacing waits.
`tests/runner/test_dataspace_check_flow.py`: a member of CivicDataLab may upload; an account outside it is
reported; the check creates nothing.

#### Layer 4 — Source replay
n/a — the uploader never touches a source; the runner's replay tests feed it real checked files.

#### Layer 5 — Live smoke
On request, against a DataSpace used for testing: `cds dataspace check` with an account there, then
`DATASPACE_LIVE=true` with a live reference snapshot read from it, one scraper's full
run (expect drafts, nothing published), then the same run again (expect no calls), then a metadata-only change
(expect update only, still a draft); publish one dataset by hand and change its metadata again (expect the status
read, then unpublish/update/publish).

#### Layer 6 — Full dev run
On request: press "Run scraper" in `full` mode for one scraper on the live server, then check its drafts on
DataSpace and the result in the ledger.

### LLM-judge points
n/a — all assertions are deterministic.

## Limitations & future work
- The dry run and the preview plan from the ledger and never ask DataSpace, so for a dataset a person has
  published since, they show its metadata edits without the unpublish and publish that a live upload adds.
- The test responses were written from DataSpaceBackend's schema, not recorded from a running DataSpace; re-record
  them against a DataSpace used for testing.
- Recovery after a crash during `addDataset` relies on DataSpace naming new datasets "New dataset …" and on one
  upload at a time per machine; a person, or another machine, creating an untitled draft in the same
  organisation at the same moment makes recovery stop and ask rather than guess (or, with exactly one such
  draft, adopt it).
