# How the uploader works

`cds_uploader/` puts datasets on CivicDataSpace (DataSpace). It was written for DataSpace-Scrapers, where
scrapers download government files and a runner hands them to the uploader. This repo copies it to upload
datasets we already have, in bulk, without scrapers.

This document covers:

1. [What the uploader is](#1-what-the-uploader-is)
2. [How one upload runs](#2-how-one-upload-runs)
3. [How it handles metadata](#3-how-it-handles-metadata)
4. [Uploading on our own, without scrapers](#4-uploading-on-our-own-without-scrapers)
5. [Rules and limits to keep in mind](#5-rules-and-limits-to-keep-in-mind)

`cds_uploader/architecture.md` is the original, more detailed write-up from DataSpace-Scrapers.

---

## 1. What the uploader is

The uploader takes two kinds of input and turns them into calls to DataSpace's GraphQL API:

- **`DatasetSpec`**: how one dataset should look on DataSpace (title, description, tags, licence, sectors,
  geographies, metadata items, column descriptions, data dictionaries).
- **`FileSpec`**: one file to upload into that dataset, with its period, fingerprint and size.

It knows only DataSpace ids and values. It never reads YAML, CSV manifests or human names for sectors. Whatever
calls it must turn those into ids first (section 3).

Three facts shape everything else:

- **GraphQL is the only way to write.** Everything goes to `{DATASPACE_URL}/api/graphql`. DataSpace has no API keys,
  and its published SDK cannot upload or publish.
- **It acts as one person.** It signs in with a real DataSpace account's email and password. There is no
  service account.
- **It never publishes a new dataset.** New datasets are left as drafts. A person checks each one on the DataSpace
  website and publishes it there.

### The files

| File | What it does |
| --- | --- |
| `keycloak.py` | Gets Keycloak tokens from the account's email and password, and renews them |
| (`cds_bulk/browser_sign_in.py`) | Written here, not copied: signs in with a Keycloak token copied from the browser instead (Step 1) |
| `auth.py` | Swaps a Keycloak token for a DataSpace token, and renews it before it expires |
| `graphql.py` | `DataSpaceClient`: sends one GraphQL call, uploads files, retries safely |
| `documents.py` | The exact text of every mutation |
| `queries.py` | The read-only queries (status, resources, column table, drafts, organisation listing) |
| `responses.py` | Reads DataSpace's three answer shapes; turns hidden refusals into errors |
| `specs.py` | `DatasetSpec`, `FileSpec`, `ColumnSpec`, `DictionarySpec`, `MetadataEntry`, `NamedId` |
| `state.py` | `DatasetState`, `ResourceState`: what DataSpace already has, as last recorded |
| `store.py` | `UploadStore`: the interface for recording every step; `MemoryUploadStore` for tests |
| `mapper.py` | `plan_dataset`: the ordered list of calls that brings one dataset up to date |
| `operations.py` | One planned call, with placeholders for ids that don't exist yet |
| `steps.py` | `send_operation`: sends one call and records its result |
| `sync.py` | `upload_dataset`: recover, plan, send, for one dataset |
| `recovery.py` | After a crash, finds what DataSpace created but we never recorded |
| `status.py` | Asks DataSpace whether a person has published a dataset |
| `pacing.py` | `UploadPacer`: stays under DataSpace's hourly request limit |
| `listing.py` | Reads every dataset in an organisation, page by page |
| `membership.py` | Checks that the account belongs to the organisation |
| `dryrun.py` | Writes the planned calls as JSON instead of sending them |
| `preview.py` | A Markdown preview of what DataSpace will receive |

`cds_toolkit/periods.py` (period parsing) and `cds_runner/columns.py` (reading a file's column names the way
DataSpace does) came along because the uploader and its tests need them.

---

## 2. How one upload runs

```
  your datasets ──► DatasetSpec + FileSpec ──► upload_dataset()
                                                  │
                     ┌────────────────────────────┼──────────────────────────┐
                     ▼                            ▼                          ▼
              Keycloak (sign in)          DataSpace /api/graphql      UploadStore (your record)
              auth.civicdatalab.in        one call at a time          read before planning,
                                                                      written after every call
```

### Step 1: sign in

1. **Keycloak token.** A form POST to
   `{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token` with `grant_type=password`, the
   account's username and password, `scope=openid` and `client_id=dataspace`. Later tokens come from the refresh
   token until Keycloak ends the session; then it signs in with the password again.
2. **DataSpace token.** `POST {DATASPACE_URL}/api/auth/keycloak/login/` with `{"token": "<keycloak token>"}`
   returns `{"access": "<DataSpace token>"}`. It is reused until a minute before it expires, or until a 401.
3. **Every call** then sends `Authorization: Bearer <DataSpace token>`. Calls about the organisation's datasets
   also send `organization: <org slug>`.

| Setting | Value |
| --- | --- |
| `KEYCLOAK_URL` | `https://auth.civicdatalab.in` |
| `KEYCLOAK_REALM` | `DataSpace` |
| `KEYCLOAK_CLIENT_ID` | `dataspace` (a public client, so no secret) |
| `DATASPACE_URL` | The API host, not the website. DataSpace-Scrapers' reference copy was read from `https://dev.api.civicdataspace.in`; get the production host from the maintainer |
| `DATASPACE_USERNAME` / `DATASPACE_PASSWORD` | The account's DataSpace website email and password |

A refused password is never sent twice by the same process, so a big batch can't lock the account. An account
that signs in only with Google, or with two-step verification, has no password to send and can't be used.

#### Instead: a browser token (`KEYCLOAK_ACCESS_TOKEN`)

CDL's `dataspace` Keycloak client needs a secret we don't have, so the password grant is refused with "Invalid
client or Invalid client credentials". Until CDL provides it, `cds_bulk/browser_sign_in.py` signs in with a
Keycloak access token copied from the browser after signing in on the website (`access_token` from the website's
`/api/auth/session`). When `KEYCLOAK_ACCESS_TOKEN` is set it is used, and the `KEYCLOAK_*`, username and
password settings are not needed:

1. **Exchange, once.** `POST {DATASPACE_URL}/api/auth/keycloak/login/` with `{"token": "<browser token>"}`
   returns `{"access", "refresh", "user"}`. An expired browser token (by its `exp`) is not sent at all.
2. **Renew with DataSpace's refresh token.** `POST {DATASPACE_URL}/api/auth/token/refresh/` with
   `{"refresh": "<refresh token>"}` returns a new `{"access"}`, a minute before the last one expires or after a
   401. A rotated refresh token in the answer is kept. The browser token is not sent again while this works.
3. **When the refresh is refused**, the browser token is sent once more if it has not expired. Otherwise, or if
   DataSpace refuses it, the sign-in fails with a `SignInError` asking for a fresh token, and the upload stops.
   A refused browser token is never sent twice by the same process.

DataSpace sets no lifetimes for its own tokens, so simplejwt's defaults apply: 5 minutes for the access token
and a day for the refresh token (not rotated). Both paths are exempt from DataSpace's rate limit. This is
DataSpace's backend at the time of writing (`api/urls.py`, `authorization/views.py`), not a documented contract.
`cds_uploader/` is unchanged: `BrowserTokenAuth` subclasses its `DataSpaceAuth`.

### Step 2: recover

If an earlier run died after DataSpace created something but before we recorded its id, `recovery.py` looks on
DataSpace for it first. "Never twice" below explains how.

### Step 3: plan

`plan_dataset(spec, files, state)` compares what you want with what the store says DataSpace has, and returns only
the calls needed. It is a pure function: the same inputs always give the same calls in the same order. The dry
run, the preview and the live upload all come from this one plan.

**A new dataset** gets these calls:

| # | Call | What it sends |
| --- | --- | --- |
| 1 | `addDataset` | Nothing. DataSpace creates an empty draft called "New dataset …" and returns its id |
| 2 | `updateDataset` | Title, description, tags, licence, access type |
| 3 | `addUpdateDatasetMetadata` | Every metadata item, sector ids, geography ids, licence, access type |
| 4 | `createFileResources` | The file, as a multipart upload. Returns the new resource's id |
| 5 | `updateFileResource` | The resource's name, its description, and whether DataSpace shows a preview |
| 6 | `resourceById { schema }` | A read: the ids of the column table DataSpace built from the file |
| 7 | `updateFileResourceSchema` | A description for each column |

Steps 4 to 7 repeat for every file. Steps 6 and 7 happen only for CSV, XLS, XLSX and JSON files that have column
descriptions. A data dictionary goes up the same way as one more resource.

**An existing dataset** gets only what changed:

| What changed | Calls | Does a published dataset stay public? |
| --- | --- | --- |
| Nothing (same file fingerprint) | None | Yes |
| A new period or part | Upload it, name it, describe its columns | Yes |
| A new file for a known period | `updateFileResource` with the file; DataSpace keeps the old version | Yes |
| Column descriptions | `updateFileResourceSchema` | Yes |
| Title, description, tags, sectors, geographies, metadata | `unPublishDataset`, `updateDataset`, `addUpdateDatasetMetadata`, `publishDataset` | Taken down while editing, then published again |

DataSpace edits dataset metadata only on drafts. So before a metadata change, the uploader asks DataSpace whether a
person has published the dataset. If so, it takes it down, edits it and publishes it again; a draft stays a draft.

### Step 4: send

`send_operation` sends each call in order. For calls that create something, it writes "started" to the store
before sending and the new id after. Placeholder ids in the plan (`<id of dataset …>`) are filled in from the
store just before each call.

The client (`graphql.py`) retries what is safe to retry:

| What came back | What happens |
| --- | --- |
| Never reached DataSpace, or 429 / 503 | Retried 3 times after 2, 4 and 8 seconds, or `Retry-After` up to 5 minutes |
| Timeout or 5xx on a call that can safely repeat | Retried the same way |
| Timeout or 5xx on a create | `UnsureWriteError`: it may have landed, so the next run looks before creating again |
| 401 | Signs in again, once |
| GraphQL `errors`, `success: false`, or `OperationInfo.messages` | `DataSpaceRefusedError`, never retried |

A refusal stops that one dataset. The caller records it and carries on with the next dataset.

### Never twice

Creating is the only step that can't simply be repeated. Three things make re-runs safe:

- **The store.** Every result is recorded before the next call, so a re-run plans against the truth and sends
  only what is missing. A complete upload, run again, sends nothing.
- **Recovery.** If a create was "started" but no id was saved, the uploader looks on DataSpace:
  - for a dataset, among the organisation's 50 newest drafts, for an untitled "New dataset …" draft that no
    record claims, created within a day. One is adopted; none means create again; several stop for a person;
  - for a file, among the dataset's resources, for an unclaimed one named after our file. One is adopted; none
    means upload again.
- **The source identifier.** Every dataset carries a metadata item, `Source identifier`, with a value unique to
  it. If the store is ever lost, the datasets can be found again by reading the organisation (`listing.py`) and
  matching that value.

---

## 3. How it handles metadata

Metadata takes two steps:

1. **Something builds a `DatasetSpec`.** In DataSpace-Scrapers that is the runner, from each scraper's
   `metadata.yaml`. Here, it will be our own code (section 4).
2. **The uploader sends the `DatasetSpec`**, always the same way.

### What a `DatasetSpec` holds, and where it goes on DataSpace

| `DatasetSpec` field | Type | Sent in | Notes |
| --- | --- | --- | --- |
| `key` | str | Nothing; it is how the store knows the dataset | Must never change once uploaded |
| `organization` | str | The `organization` header | `civicdatalab` in DataSpace-Scrapers |
| `title` | str | `updateDataset.title` | |
| `description` | str (HTML) | `updateDataset.description` | At most 1,000 characters, tags included. Shown unsanitised, so escape all text |
| `tags` | list[str] | `updateDataset.tags` | Free text. The data team's rule is 3 to 8 |
| `license` | str | Both `updateDataset` and `addUpdateDatasetMetadata` | A DataSpace licence code (section 5) |
| `access_type` | str | Both, as `accessType` | `PUBLIC` |
| `sectors` | list[NamedId[str]] | `addUpdateDatasetMetadata.sectors` (ids) | The data team's rule is 1 to 3 |
| `geographies` | list[NamedId[int]] | `addUpdateDatasetMetadata.geographies` (ids) | At least 1 |
| `metadata` | list[MetadataEntry] | `addUpdateDatasetMetadata.metadata` as `{id, value}` | Must include `Source Website` and `Source identifier` |
| `resource_name` | str | `updateFileResource.name` for each file | A template: `{period}` and `{part}` are filled in per file |
| `columns` | list[ColumnSpec] | `updateFileResourceSchema` per table file | Matched to DataSpace's column names; at most 1,000 characters each |
| `dictionaries` | list[DictionarySpec] | Uploaded as extra resources | Optional |
| `scraper_id` | str | Not sent; shown in the preview heading | It is part of the fingerprint, so keep it stable |
| `description_preview` | str (Markdown) | Not sent; used in the preview only | Optional |

### Names become ids

DataSpace knows sectors, geographies and metadata items only by internal id, and ids differ between DataSpace
instances. DataSpace-Scrapers keeps a copy of the lists in `dataspace/reference.json`, read with one public query
(`ReferenceSnapshot` in its `cds_runner/reference_fetch.py`). From the copy read from the dev API:

| List | Count | Example |
| --- | --- | --- |
| Sectors | 9 | Climate Action = `c56f2df6-fc0c-4df2-b26c-311b373aa1ed` |
| Geographies | 233 | India = `2` (whole-number ids, each with a parent) |
| Metadata items | 3 | Source Website = `"5"`, Date of Creation of Dataset = `"13"`, Source identifier = `"14"` |
| Licences | 60 | `GOVERNMENT_OPEN_DATA_LICENSE`, `CC_BY_4_0_ATTRIBUTION` |
| Tags already in use | 347 | Reuse one when it fits |

Read the lists from the same DataSpace you upload to. Ids from the dev API sent to production would point at the
wrong sectors and items, or at nothing.

### How DataSpace-Scrapers fills a `DatasetSpec` from `metadata.yaml`

This is the logic our own manifest code will need to repeat, or deliberately simplify.

- **Defaults.** A `defaults:` block applies to every dataset in the file. A dataset's own list (tags, sectors,
  geographies) replaces the default list; its `metadata:` merges with the default by label.
- **Description.** It is written from separate fields in the order the data team's guidelines ask for
  (DataSpace-Scrapers' `cds_runner/description.py`): the summary; then "Details" (places covered and smallest
  unit, period and update frequency, a link to the source, time step, languages); then "How it was made"; then
  "Before you use it" (caveats). Only `<p>`, `<ul>`, `<li>`, `<strong>` and `<a href>` are used, all text is
  escaped, and `cds validate` checks the 1,000-character limit.
- **Ids.** Sector, geography and metadata-item names are looked up in `reference.json`. An unknown name or a
  geography name that matches two places stops the upload.
- **Source identifier.** Added by the code, never written by hand:
  `dataspace-scrapers/<scraper_id>/<dataset_key>`.
- **Columns.** Each described column becomes a `ColumnSpec` whose text is the description followed by
  `Unit: <unit>.`. A column marked `from` / `until` a period is only described on files in that range.
- **Data dictionaries.** A CSV with one row per column (`column_name, description, data_type, unit,
  allowed_values, is_key, notes`), uploaded beside the data files as `<dataset_key>_dictionary.csv`.
- **Resource names.** For example `"Hourly AQI, {part}, {period}"` becomes "Hourly AQI,
  site-1406-secretariat-amaravati-appcb, October 2026".

### How metadata changes are detected

`DatasetSpec.fingerprint()` is a SHA-256 of every field sent with the dataset, plus `scraper_id`; the preview text,
columns and dictionaries are left out. After `addUpdateDatasetMetadata` succeeds, the fingerprint is saved. On the
next run, a different fingerprint means "send the metadata again", and nothing else does.

Column descriptions have their own fingerprint per resource, so changing them never takes a published dataset down.

### Rules DataSpace forces

- **Licence and access type go in both dataset calls**, and `previewEnabled` in every resource update. DataSpace
  resets whatever is left out.
- **The full metadata list goes every time.** DataSpace replaces the list whole, so an item left out is deleted.
- **A dataset is never created without files.** If none would be uploaded, nothing is created.
- **DataSpace's publish button stays off** until a dataset has at least one sector and one tag.

---

## 4. Uploading on our own, without scrapers

In DataSpace-Scrapers, the runner does a lot around the uploader. Without it, this repo has to provide those parts
itself.

**`cds_bulk/` now provides every part in the table below** (README.md shows how to use it):

- an Excel workbook stands in for `metadata.yaml`;
- `cds_bulk/rules.py` stands in for `cds validate`;
- `cds_bulk/file_checks.py` checks and fingerprints the files;
- the scrapers' SQLite ledger is the store and the call log;
- `cds_bulk/adoption.py` adopts datasets by their `dataspace-bulk/<project>/<key>` Source identifier.

`cds-bulk` uploads each dataset for the first time, and the data team maintains it by hand once published. So
it uses less of the uploader than the scrapers do. It never edits a published dataset: it asks DataSpace first
and skips it. It never publishes or unpublishes (`cds_bulk/guard.py`). And it never uses
`unpublish_for_resource_changes`. The uploader's own unpublish, edit and republish path, described in this
document, is therefore never taken from here.

The rest of this section explains what each part had to do. The code examples show the uploader called by hand.

### What the runner did, and what we need instead

| The runner's job in DataSpace-Scrapers | Copied here? | What this repo needs |
| --- | --- | --- |
| Read `metadata.yaml`, apply defaults, write the description | No | A manifest format (YAML or CSV, one entry per dataset) and code that builds a `DatasetSpec` from it |
| Look up ids in `reference.json` | No | A copy of the reference lists from the target DataSpace, and the lookups |
| Check metadata against the data team's rules (`cds validate`) | No | Our own checks: licence code, counts, lengths, required items |
| Download and check files, record their period, SHA-256, size | No | A `FileSpec` per file we already have, with its period |
| Keep a SQLite ledger (implements `UploadStore`) | No | A store that survives between runs. **`MemoryUploadStore` forgets everything when the process ends** |
| Open a signed-in client from settings | No | A dozen lines of wiring (below) |
| Record calls for the hourly limit (`CallLog`) | Interface only | A persistent call log if several runs or machines share an IP address |
| Adopt datasets another machine uploaded | No (`listing.py` is) | Only needed if more than one machine uploads the same datasets |
| Plan, send, retry, recover, pace, preview | **Yes** | Use as is |

### What a file needs

Every `FileSpec` needs:

- **A period in canonical form**: `2024`, `FY2023-24`, `2024-Q1`, `FY2024-25-Q1`, `2024-01` or `2024-01-15`.
  The planner sorts files by period, so this is required. `cds_toolkit/periods.py` parses periods from text
  (`parse_period`) and prints the label DataSpace shows (`period.label`).
- **A unique (period, part) pair within its dataset.** Each pair is one resource on DataSpace. If a dataset has
  several files for the same period (one per state, say), give each a `part`.
- **Its SHA-256 and size**, so a re-run can tell whether the file changed.
- **Its format** (`CSV`, `XLSX`, `XLS`, `JSON`, `PDF`, …) and the source URL, which goes into the resource
  description.

### A dry run with no sign-in

This runs offline and shows the calls one dataset would get. It was run against this repo's copy of the uploader
with a one-line test CSV.

```python
import hashlib
from pathlib import Path

from cds_uploader.dryrun import describe_operations
from cds_uploader.mapper import plan_dataset
from cds_uploader.specs import ColumnSpec, DatasetSpec, FileSpec, MetadataEntry, NamedId
from cds_uploader.state import DatasetState

path = Path("data/rainfall_2023.csv")
data = path.read_bytes()

spec = DatasetSpec(
    scraper_id="bulk-2026-12",  # a stable label for this batch
    key="kerala-rainfall",  # unique and permanent
    organization="civicdatalab",
    title="Annual rainfall by state, Kerala",
    description="<p>Annual rainfall in Kerala.</p>",
    tags=["rainfall", "climate", "kerala"],
    license="CC_BY_4_0_ATTRIBUTION",
    access_type="PUBLIC",
    sectors=[NamedId("Climate Action", "c56f2df6-fc0c-4df2-b26c-311b373aa1ed")],
    geographies=[NamedId("India", 2)],
    metadata=[
        MetadataEntry("Source Website", "5", "https://example.gov.in/rainfall"),
        MetadataEntry("Source identifier", "14", "dataspace-bulk/2026-12/kerala-rainfall"),
    ],
    resource_name="Rainfall, {period}",
    columns=[ColumnSpec("Value", "Rainfall in the year. Unit: mm.")],
)
file = FileSpec(
    dataset_key=spec.key,
    period="2023",
    period_label="2023",
    part=None,
    path=path,
    file_name=path.name,
    sha256=hashlib.sha256(data).hexdigest(),
    size=len(data),
    format="CSV",
    source_url="https://example.gov.in/rainfall",
)

plan = plan_dataset(spec, [file], DatasetState.new())
for op in describe_operations(plan.operations):
    print(op["step"], op["operation"], "-", op["purpose"])
```

Output:

```
1 addDataset - Create the dataset (a draft)
2 updateDataset - Set the title, description, tags, licence and access
3 addUpdateDatasetMetadata - Set every metadata item, the sectors and geographies, licence and access
4 createFileResources - Upload rainfall_2023.csv as a new resource
5 updateFileResource - Name the 2023 resource
6 updateFileResourceSchema - Describe the 1 columns of the 2023 resource (DataSpace's column ids are read first)
```

`cds_uploader/preview.py`'s `render_preview` turns the same plan into a Markdown preview, worth checking before a
live run.

### A live upload

This is how DataSpace-Scrapers wires the pieces together (its `cds_runner/dataspace_connection.py` and
`cds_runner/flows/upload.py`), cut down. **It has not been run from this repo.** Try it first against a test
DataSpace.

```python
import os
from datetime import UTC, datetime

import httpx

from cds_uploader.auth import DataSpaceAuth, SignInError
from cds_uploader.graphql import (
    DataSpaceClient,
    DataSpaceRefusedError,
    DataSpaceUnavailableError,
    UnsureWriteError,
)
from cds_uploader.keycloak import Credentials, KeycloakClient, KeycloakSession
from cds_uploader.pacing import MemoryCallLog, UploadPacer
from cds_uploader.recovery import RecoveryError
from cds_uploader.steps import MissingIdError
from cds_uploader.sync import upload_dataset

dataspace_url = os.environ["DATASPACE_URL"]
http = httpx.Client(follow_redirects=False)
session = KeycloakSession(
    KeycloakClient(
        os.environ["KEYCLOAK_URL"], os.environ["KEYCLOAK_REALM"], os.environ["KEYCLOAK_CLIENT_ID"]
    ),
    Credentials(os.environ["DATASPACE_USERNAME"], os.environ["DATASPACE_PASSWORD"]),
    http,
)
pacer = UploadPacer(MemoryCallLog(), posts_per_hour=900)  # a persistent CallLog if runs overlap
client = DataSpaceClient(
    dataspace_url,
    DataSpaceAuth(dataspace_url, session.access_token, http),
    http,
    before_post=pacer.before_post,
)

store = ...  # your persistent UploadStore (see below)
now = lambda: datetime.now(UTC)

failures = {}
for spec, files in datasets:  # built from your manifest
    try:
        upload_dataset(spec, files, store, client, pacer, now)
    except (
        DataSpaceRefusedError,
        DataSpaceUnavailableError,
        UnsureWriteError,
        RecoveryError,
        MissingIdError,
        SignInError,
    ) as error:
        failures[spec.key] = str(error)  # record it and carry on; the next run resumes
```

Before the first upload, check the account can upload to the organisation: `membership.is_member(client,
"civicdatalab")`.

### The store

`UploadStore` (`cds_uploader/store.py`) has 20 methods. `MemoryUploadStore` in the same file implements them all
in memory and is the clearest guide to what each must do. A real store must:

- **Survive between runs and crashes.** Write each change at once (SQLite with a commit per method is enough).
  DataSpace-Scrapers' version is `cds_runner/ledger/dataspace.py`, with the tables `dataspace_datasets`,
  `dataspace_resources` and `dataspace_dictionaries`.
- **Key datasets uniquely across everything the store holds.** The uploader looks datasets up by `spec.key`
  alone. DataSpace-Scrapers scopes keys per scraper; a bulk store could scope them per batch, or make every key
  unique.
- **Belong to one DataSpace.** Ids from one instance mean nothing on another, so keep one store per
  `DATASPACE_URL`.

If the store is lost, every dataset will be created again unless you rebuild it first. To rebuild it, read the
organisation with `listing.read_organization_datasets` and match each dataset's `Source identifier`.

### What to decide before the first live run

- [ ] **Which account and organisation.** The organisation is CivicDataLab (`dataspace/policy.yaml`). Each
      person uploads with their own account, which must be a member allowed to add datasets
      (`cds-bulk dataspace check`).
- [ ] **The production `DATASPACE_URL`**, and reference lists read from it (`cds-bulk reference refresh`).
- [x] **The source-identifier prefix:** `dataspace-bulk/<project>/<key>` (`source_identifier_prefix` in
      `dataspace/policy.yaml`). It differs from `dataspace-scrapers/`, so neither tool mistakes the other's
      datasets for its own.
- [ ] **Where it runs.** Not on the scraper server: the hourly limit is per IP address, and the two tools would
      share it without knowing.
- [ ] **When it runs.** Recovery assumes one uploader per organisation. If the scrapers and this tool both create
      untitled drafts in the same organisation at the same moment, one can adopt the other's draft. Upload when
      the scrapers aren't, or to another organisation.
- [ ] **Who publishes.** Every new dataset arrives as a draft. Someone has to check and publish each one, so a
      large batch means a long review queue.

---

## 5. Rules and limits to keep in mind

| Limit | Value | Where it comes from |
| --- | --- | --- |
| Requests per hour | 1,000 POSTs per IP address, reads included; the uploader stays under 900 | DataSpace's rate limit |
| Gap between new datasets | 1.1 s | Two datasets created in the same second get the same slug, and the second fails |
| Largest file | 50 MB; bigger files are held for a person | DataSpace-Scrapers' setting; DataSpace's production limit is still to be confirmed |
| Description | 1,000 characters of HTML | DataSpace |
| Column description | 1,000 characters | DataSpace |
| Calls per new file | 2, plus 2 more if its columns are described | The plan in section 2 |
| Calls per new dataset | 3, plus 4 for its data dictionary | The plan in section 2 |

At 900 calls an hour, a dataset with one described table file and its data dictionary takes 11 calls (3 + 4 + 4).
That is about 80 such datasets an hour. `cds-bulk preview` prints the count and the hours for a workbook.
DataSpace-Scrapers estimates 100,000 table files at about 19 days of nonstop uploading.

**The limit is per IP address, not per person.** DataSpace counts every POST from one address, and every GraphQL
call is a POST, reads included (`api/middleware/rate_limit.py` in DataSpaceBackend: 1,000 an hour; signing in is
exempt). Each machine's pacer only knows its own calls:

- Two people uploading from one office network share 1,000 calls between them, and may go over. Run one bulk
  upload per network at a time.
- DataSpace exempts the addresses in its `RATE_LIMIT_WHITELIST_IPS` setting. For a very large batch, ask the
  DataSpace team to add the uploading machine's address. This is still unsettled for the scraper server too.
- A development instance may switch the limit off (`RATE_LIMIT_ENABLED`). A run on dev proves nothing about
  pacing; `tests/uploader/test_pacing.py` covers that.

**One uploader per organisation at a time.** If a dataset's creation is interrupted, recovery adopts an untitled
"New dataset …" draft that its own store doesn't claim. If two uploaders (two people, or this tool and the
scraper server) create datasets in CivicDataLab at the same moment, one can adopt the other's draft. Agree in
the team channel who is uploading. Never upload while the scraper server is uploading.

**Licence codes must be DataSpace's exact names.** The uploader doesn't check them; DataSpace refuses an unknown
one. Common ones:

| The source states | `license` |
| --- | --- |
| Government Open Data License – India | `GOVERNMENT_OPEN_DATA_LICENSE` |
| CC BY 4.0 | `CC_BY_4_0_ATTRIBUTION` |
| CC BY-SA 4.0 | `CC_BY_SA_4_0_ATTRIBUTION_SHARE_ALIKE` |
| CC BY-NC 4.0 | `CC_BY_NC_4_0` |
| CC0 1.0 | `CC0_1_0` |

**Errors never contain secrets.** Passwords, tokens and the client secret are kept out of logs and error messages;
logs carry only the operation name, status, attempt and timing. Keep it that way in any code added here.
