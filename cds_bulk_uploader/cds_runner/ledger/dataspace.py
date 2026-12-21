"""
What we created on DataSpace, as the ledger remembers it: one row per dataset (its
DataSpace id, whether it is published, whether we took it back to draft to edit and must
publish it again, the fingerprint of the metadata last applied), one row per resource (its
id, the fingerprint of the file DataSpace has and of the column descriptions last written
onto its table) and one row per data dictionary (the same, by file name; dictionaries
belong to no period, so scrapers never see them among the files DataSpace has).

These rows are written by the uploader step by step (LedgerUploadStore), each committed the
moment it happens, so a crash resumes instead of creating a second dataset or resource.
The pacer's record of recent DataSpace calls (LedgerCallLog) lives here too, so DataSpace's
hourly limit holds across every run on the server; it keeps a day of calls for the progress
report.
"""

import sqlite3
from datetime import datetime

from cds_runner.ledger.connection import write_transaction
from cds_runner.ledger.times import from_text, to_text
from cds_toolkit.known import KnownFile
from cds_uploader.state import DatasetState, ResourceState
from cds_uploader.store import ExistingDictionary, ExistingResource, PendingUpload, Slot

# A day and an hour: the pacer looks back an hour, the progress report a day.
CALL_LOG_KEEP_SECONDS = 25 * 3600


def known_files_for(connection: sqlite3.Connection, scraper_id: str) -> dict[str, list[KnownFile]]:
    """
    The files DataSpace already has for each of a scraper's datasets (for ctx.known). A file
    restored by `cds ledger rebuild` or taken over from another machine has no fingerprint
    (None), but is listed all the same, so the scraper can still skip its period.
    """
    rows = connection.execute(
        "SELECT dataset_key, period, part, sha256, size FROM dataspace_resources "
        "WHERE scraper_id = ? AND resource_id IS NOT NULL "
        "ORDER BY dataset_key, period, part",
        (scraper_id,),
    ).fetchall()
    known: dict[str, list[KnownFile]] = {}
    for row in rows:
        known.setdefault(row["dataset_key"], []).append(
            KnownFile(
                period=row["period"],
                part=row["part"] or None,
                sha256=row["sha256"] or None,
                size=row["size"] or 0,
            )
        )
    return known


class LedgerUploadStore:
    """
    The uploader's UploadStore, kept in the ledger: every step is committed the moment it
    happens, so a new process (after a crash or a restart) continues from it.
    `file_runs` says which run's file record each (dataset, period, part) belongs to.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        scraper_id: str,
        file_runs: dict[tuple[str, str, str | None], int],
    ) -> None:
        self._db = connection
        self._scraper = scraper_id
        self._file_runs = file_runs

    def dataset_state(self, key: str) -> DatasetState:
        row = self._dataset_row(key)
        if row is None:
            return DatasetState.new()
        resources = {
            (r["period"], r["part"] or None): _resource_state(r, r["format"])
            for r in self._db.execute(
                "SELECT * FROM dataspace_resources WHERE scraper_id = ? AND dataset_key = ? "
                "AND resource_id IS NOT NULL",
                (self._scraper, key),
            )
        }
        dictionaries = {
            r["file_name"]: _resource_state(r, "CSV")
            for r in self._db.execute(
                "SELECT * FROM dataspace_dictionaries WHERE scraper_id = ? AND dataset_key = ? "
                "AND resource_id IS NOT NULL",
                (self._scraper, key),
            )
        }
        return DatasetState(
            dataset_id=row["dataset_id"],
            published=bool(row["published"]),
            metadata_fingerprint=row["metadata_fp"],
            resources=resources,
            republish=bool(row["republish"]),
            dictionaries=dictionaries,
        )

    def known_dataset_ids(self) -> set[str]:
        rows = self._db.execute(
            "SELECT dataset_id FROM dataspace_datasets WHERE dataset_id IS NOT NULL"
        )
        return {row[0] for row in rows}

    def create_started_at(self, key: str) -> datetime | None:
        row = self._dataset_row(key)
        return from_text(row["create_started_at"]) if row and row["create_started_at"] else None

    def note_create_started(self, key: str, organization: str, now: datetime) -> None:
        self._db.execute(
            """
            INSERT INTO dataspace_datasets
                (scraper_id, dataset_key, organization, create_started_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (scraper_id, dataset_key) DO UPDATE SET
                create_started_at = excluded.create_started_at, updated_at = excluded.updated_at
            """,
            (self._scraper, key, organization, to_text(now), to_text(now)),
        )

    def clear_create_started(self, key: str) -> None:
        self._update_dataset(key, "create_started_at = NULL")

    def save_dataset_id(self, key: str, dataset_id: str, now: datetime) -> None:
        self._update_dataset(
            key,
            "dataset_id = ?, create_started_at = NULL, updated_at = ?",
            dataset_id,
            to_text(now),
        )

    def save_metadata_applied(self, key: str, fingerprint: str, now: datetime) -> None:
        self._update_dataset(key, "metadata_fp = ?, updated_at = ?", fingerprint, to_text(now))

    def set_published(self, key: str, published: bool, now: datetime) -> None:
        if published:
            self._update_dataset(key, "published = 1, republish = 0, updated_at = ?", to_text(now))
        else:
            self._update_dataset(key, "published = 0, updated_at = ?", to_text(now))

    def note_republish(self, key: str, now: datetime) -> None:
        self._update_dataset(key, "republish = 1, updated_at = ?", to_text(now))

    def adopt_dataset(
        self, key: str, organization: str, dataset_id: str, published: bool,
        resources: list[ExistingResource], now: datetime,
        dictionaries: tuple[ExistingDictionary, ...] = (),
    ) -> None:  # fmt: skip
        """Writes in a dataset found on DataSpace with its resources and dictionaries, in one
        transaction."""
        with write_transaction(self._db):
            cursor = self._db.execute(
                """
                INSERT INTO dataspace_datasets (scraper_id, dataset_key, organization, dataset_id,
                    published, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (scraper_id, dataset_key) DO UPDATE SET
                    dataset_id = excluded.dataset_id, published = excluded.published,
                    organization = excluded.organization, create_started_at = NULL,
                    updated_at = excluded.updated_at
                WHERE dataspace_datasets.dataset_id IS NULL
                """,
                (self._scraper, key, organization, dataset_id, int(published), to_text(now)),
            )
            if cursor.rowcount == 0:
                return  # this ledger already has an id for it
            for item in resources:
                restore_resource(
                    self._db, self._scraper, key, item.slot, item.resource, item.file_name, now
                )
            for found in dictionaries:
                restore_dictionary(
                    self._db, self._scraper, key, found.file_name, found.resource, now
                )

    def pending_uploads(self, key: str) -> dict[Slot, PendingUpload]:
        rows = self._db.execute(
            "SELECT * FROM dataspace_resources WHERE scraper_id = ? AND dataset_key = ? "
            "AND resource_id IS NULL AND upload_started_at IS NOT NULL",
            (self._scraper, key),
        )
        return {
            (r["period"], r["part"] or None): PendingUpload(
                r["file_name"], r["sha256"] or "", r["size"] or 0, r["format"]
            )
            for r in rows
        }

    def note_upload_started(
        self, key: str, slot: Slot, pending: PendingUpload, now: datetime
    ) -> None:
        self._db.execute(
            """
            INSERT INTO dataspace_resources (scraper_id, dataset_key, period, part, file_name,
                sha256, size, format, upload_started_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (scraper_id, dataset_key, period, part) DO UPDATE SET
                file_name = excluded.file_name, sha256 = excluded.sha256, size = excluded.size,
                format = excluded.format, upload_started_at = excluded.upload_started_at,
                updated_at = excluded.updated_at
            WHERE dataspace_resources.resource_id IS NULL
            """,
            (
                self._scraper, key, slot[0], slot[1] or "", pending.file_name, pending.sha256,
                pending.size, pending.format, to_text(now), to_text(now),
            ),
        )  # fmt: skip

    def clear_upload_started(self, key: str, slot: Slot) -> None:
        self._db.execute(
            "DELETE FROM dataspace_resources WHERE scraper_id = ? AND dataset_key = ? "
            "AND period = ? AND part = ? AND resource_id IS NULL",
            (self._scraper, key, slot[0], slot[1] or ""),
        )

    def save_resource(self, key: str, slot: Slot, resource: ResourceState, now: datetime) -> None:
        self._db.execute(
            """
            INSERT INTO dataspace_resources (scraper_id, dataset_key, period, part, file_name,
                resource_id, sha256, size, name, format, columns_fp, upload_started_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            ON CONFLICT (scraper_id, dataset_key, period, part) DO UPDATE SET
                resource_id = excluded.resource_id, sha256 = excluded.sha256, size = excluded.size,
                name = excluded.name, format = excluded.format, columns_fp = excluded.columns_fp,
                upload_started_at = NULL, updated_at = excluded.updated_at
            """,
            (
                self._scraper, key, slot[0], slot[1] or "", resource.name, resource.resource_id,
                resource.sha256, resource.size, resource.name, resource.format,
                resource.columns_fp, to_text(now),
            ),
        )  # fmt: skip

    def mark_file(self, key: str, slot: Slot, status: str, now: datetime) -> None:
        run_id = self._file_runs.get((key, slot[0], slot[1]))
        if run_id is None:
            return
        self._db.execute(
            "UPDATE files SET upload_status = ?, uploaded_at = ? "
            "WHERE run_id = ? AND dataset_key = ? AND period = ? AND part = ?",
            (status, to_text(now), run_id, key, slot[0], slot[1] or ""),
        )
        if status == "held":
            # A scheduled check holds the same large file each time; one copy on disk is enough.
            self._db.execute(
                """
                UPDATE files SET upload_status = 'superseded'
                WHERE dataset_key = ? AND period = ? AND part = ? AND run_id < ?
                    AND upload_status = 'held'
                    AND sha256 = (SELECT sha256 FROM files WHERE run_id = ? AND dataset_key = ?
                        AND period = ? AND part = ?)
                    AND run_id IN (SELECT run_id FROM runs WHERE scraper_id = ?)
                """,
                (
                    key, slot[0], slot[1] or "", run_id,
                    run_id, key, slot[0], slot[1] or "", self._scraper,
                ),
            )  # fmt: skip
        if status in ("uploaded", "unchanged"):
            # Older copies of this period still waiting must never be sent over this one.
            self._db.execute(
                """
                UPDATE files SET upload_status = 'superseded'
                WHERE dataset_key = ? AND period = ? AND part = ? AND run_id < ?
                    AND upload_status IN ('pending', 'failed')
                    AND run_id IN (SELECT run_id FROM runs WHERE scraper_id = ?)
                """,
                (key, slot[0], slot[1] or "", run_id, self._scraper),
            )

    def pending_dictionaries(self, key: str) -> dict[str, PendingUpload]:
        rows = self._db.execute(
            "SELECT * FROM dataspace_dictionaries WHERE scraper_id = ? AND dataset_key = ? "
            "AND resource_id IS NULL AND upload_started_at IS NOT NULL",
            (self._scraper, key),
        )
        return {
            r["file_name"]: PendingUpload(r["file_name"], r["sha256"], r["size"], "CSV")
            for r in rows
        }

    def note_dictionary_started(self, key: str, pending: PendingUpload, now: datetime) -> None:
        self._db.execute(
            """
            INSERT INTO dataspace_dictionaries (scraper_id, dataset_key, file_name, sha256, size,
                upload_started_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (scraper_id, dataset_key, file_name) DO UPDATE SET
                sha256 = excluded.sha256, size = excluded.size,
                upload_started_at = excluded.upload_started_at, updated_at = excluded.updated_at
            WHERE dataspace_dictionaries.resource_id IS NULL
            """,
            (
                self._scraper, key, pending.file_name, pending.sha256, pending.size,
                to_text(now), to_text(now),
            ),
        )  # fmt: skip

    def clear_dictionary_started(self, key: str, file_name: str) -> None:
        self._db.execute(
            "DELETE FROM dataspace_dictionaries WHERE scraper_id = ? AND dataset_key = ? "
            "AND file_name = ? AND resource_id IS NULL",
            (self._scraper, key, file_name),
        )

    def save_dictionary(
        self, key: str, file_name: str, resource: ResourceState, now: datetime
    ) -> None:
        self._db.execute(
            """
            INSERT INTO dataspace_dictionaries (scraper_id, dataset_key, file_name, resource_id,
                sha256, size, name, columns_fp, upload_started_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            ON CONFLICT (scraper_id, dataset_key, file_name) DO UPDATE SET
                resource_id = excluded.resource_id, sha256 = excluded.sha256, size = excluded.size,
                name = excluded.name, columns_fp = excluded.columns_fp, upload_started_at = NULL,
                updated_at = excluded.updated_at
            """,
            (
                self._scraper, key, file_name, resource.resource_id, resource.sha256,
                resource.size, resource.name, resource.columns_fp, to_text(now),
            ),
        )  # fmt: skip

    def forget_dictionary(self, key: str, file_name: str) -> None:
        self._db.execute(
            "DELETE FROM dataspace_dictionaries WHERE scraper_id = ? AND dataset_key = ? "
            "AND file_name = ?",
            (self._scraper, key, file_name),
        )

    def mark_unsent_files_failed(self, key: str, now: datetime) -> None:
        """After a dataset's upload failed: its files that never went up are marked failed."""
        for (dataset_key, period, part), run_id in self._file_runs.items():
            if dataset_key == key:
                self._db.execute(
                    "UPDATE files SET upload_status = 'failed', uploaded_at = ? WHERE run_id = ? "
                    "AND dataset_key = ? AND period = ? AND part = ? AND upload_status = 'pending'",
                    (to_text(now), run_id, key, period, part or ""),
                )

    def _dataset_row(self, key: str) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self._db.execute(
            "SELECT * FROM dataspace_datasets WHERE scraper_id = ? AND dataset_key = ?",
            (self._scraper, key),
        ).fetchone()
        return row

    def _update_dataset(self, key: str, assignments: str, *values: object) -> None:
        self._db.execute(
            f"UPDATE dataspace_datasets SET {assignments} WHERE scraper_id = ? AND dataset_key = ?",  # noqa: S608 — fixed column lists from this class
            (*values, self._scraper, key),
        )


def _resource_state(row: sqlite3.Row, file_format: str) -> ResourceState:
    return ResourceState(
        row["resource_id"],
        row["sha256"] or "",
        row["name"],
        file_format,
        row["size"] or 0,
        row["columns_fp"],
    )


class LedgerCallLog:
    """The pacer's record of recent DataSpace calls, shared by every upload on the server."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    def count_since(self, kind: str, since: float) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) FROM dataspace_calls WHERE kind = ? AND at >= ?", (kind, since)
        ).fetchone()
        return int(row[0])

    def oldest_since(self, kind: str, since: float) -> float | None:
        row = self._db.execute(
            "SELECT MIN(at) FROM dataspace_calls WHERE kind = ? AND at >= ?", (kind, since)
        ).fetchone()
        return float(row[0]) if row[0] is not None else None

    def latest(self, kind: str) -> float | None:
        row = self._db.execute(
            "SELECT MAX(at) FROM dataspace_calls WHERE kind = ?", (kind,)
        ).fetchone()
        return float(row[0]) if row[0] is not None else None

    def add(self, kind: str, at: float) -> None:
        self._db.execute("INSERT INTO dataspace_calls (kind, at) VALUES (?, ?)", (kind, at))
        self._db.execute(
            "DELETE FROM dataspace_calls WHERE kind = ? AND at < ?",
            (kind, at - CALL_LOG_KEEP_SECONDS),
        )


def restore_dataset(
    connection: sqlite3.Connection, scraper_id: str, dataset_key: str, organization: str,
    dataset_id: str, published: bool, now: datetime,
) -> bool:  # fmt: skip
    """Writes back a dataset found on DataSpace; leaves an existing row alone. True if written."""
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO dataspace_datasets (scraper_id, dataset_key, organization, dataset_id,
            published, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (scraper_id, dataset_key, organization, dataset_id, int(published), to_text(now)),
    )
    return cursor.rowcount == 1


def restore_resource(
    connection: sqlite3.Connection, scraper_id: str, dataset_key: str, slot: Slot,
    resource: ResourceState, file_name: str, now: datetime,
) -> bool:  # fmt: skip
    """Writes back a resource found on DataSpace, fingerprint unknown; True if written."""
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO dataspace_resources (scraper_id, dataset_key, period, part, file_name,
            resource_id, sha256, size, name, format, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
        """,
        (
            scraper_id, dataset_key, slot[0], slot[1] or "", file_name, resource.resource_id,
            resource.size, resource.name, resource.format, to_text(now),
        ),
    )  # fmt: skip
    return cursor.rowcount == 1


def restore_dictionary(
    connection: sqlite3.Connection, scraper_id: str, dataset_key: str, file_name: str,
    resource: ResourceState, now: datetime,
) -> bool:  # fmt: skip
    """Writes back a data dictionary found on DataSpace, fingerprint unknown; True if written."""
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO dataspace_dictionaries (scraper_id, dataset_key, file_name,
            resource_id, size, name, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            scraper_id, dataset_key, file_name, resource.resource_id, resource.size,
            resource.name, to_text(now),
        ),
    )  # fmt: skip
    return cursor.rowcount == 1
