# DataSpace responses used by the tests

These JSON files are DataSpace GraphQL responses written by hand from the `main` branch of
`CivicDataLab/DataSpaceBackend` (schema files under `api/schema/` and `api/types/`, read on
2026-10-07). They are not yet recorded from a running DataSpace: once a staging DataSpace
and the Chief Data Officer's sign-in exist, re-record them and keep only the fields the queries ask for.
They contain no tokens or personal data.

`reference.json` is different: it is a copy of the example snapshot that `dataspace/reference.json` held
before the first refresh, with placeholder ids. The tests use it so that merging a refresh of a live
DataSpace's lists (which change with DataSpace) never changes what they check.
Its `licenses` are DataSpace's own list, read on 2026-11-03, so tests check licence names against the real ones.
