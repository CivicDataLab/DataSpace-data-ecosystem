"""
Opens the ledger and brings its tables up to date.

SQLite in WAL mode with a 30-second busy wait, because several processes share it: the
worker, one process per running job, and `cds plan` / `cds enqueue` during deploys. Writes
that read-then-change take the write lock first (BEGIN IMMEDIATE) through write_transaction(),
so two processes can never both claim the same job.

Schema changes are appended to MIGRATIONS and applied in order, tracked by PRAGMA
user_version; an applied migration is never edited. The file is readable by its owner only.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = [
    """
    CREATE TABLE scrapers (
        scraper_id TEXT PRIMARY KEY,
        publisher TEXT NOT NULL,
        owner TEXT NOT NULL,
        site TEXT NOT NULL,
        success_code_fp TEXT,
        success_metadata_fp TEXT,
        attempt_code_fp TEXT,
        attempt_metadata_fp TEXT,
        attempt_outcome TEXT,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE runs (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
        scraper_id TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('full', 'sample', 'metadata-only', 're-upload')),
        reason TEXT NOT NULL,
        site TEXT NOT NULL,
        commit_sha TEXT,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'finished')),
        outcome TEXT,
        message TEXT NOT NULL DEFAULT '',
        attempts INTEGER NOT NULL DEFAULT 0,
        pid INTEGER,
        heartbeat_at TEXT,
        queued_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        run_dir TEXT,
        issue_number INTEGER,
        files_deleted_at TEXT
    );
    CREATE INDEX runs_by_status ON runs (status, queued_at);
    CREATE INDEX runs_by_scraper ON runs (scraper_id, run_id);
    CREATE TABLE files (
        run_id INTEGER NOT NULL REFERENCES runs (run_id),
        dataset_key TEXT NOT NULL,
        period TEXT NOT NULL,
        part TEXT NOT NULL DEFAULT '',
        file_name TEXT NOT NULL,
        sha256 TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        check_outcome TEXT NOT NULL,
        check_reason TEXT NOT NULL DEFAULT '',
        upload_status TEXT NOT NULL DEFAULT 'pending',
        uploaded_at TEXT,
        PRIMARY KEY (run_id, dataset_key, period, part, file_name)
    );
    CREATE TABLE dataspace_datasets (
        scraper_id TEXT NOT NULL,
        dataset_key TEXT NOT NULL,
        organization TEXT NOT NULL,
        dataset_id TEXT,
        create_started_at TEXT,
        metadata_fp TEXT,
        published INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (scraper_id, dataset_key)
    );
    CREATE TABLE dataspace_resources (
        scraper_id TEXT NOT NULL,
        dataset_key TEXT NOT NULL,
        period TEXT NOT NULL,
        part TEXT NOT NULL DEFAULT '',
        file_name TEXT NOT NULL,
        resource_id TEXT,
        sha256 TEXT,
        size INTEGER,
        name TEXT NOT NULL DEFAULT '',
        format TEXT NOT NULL DEFAULT '',
        upload_started_at TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (scraper_id, dataset_key, period, part)
    );
    """,
    """
    ALTER TABLE files ADD COLUMN format TEXT NOT NULL DEFAULT '';
    ALTER TABLE files ADD COLUMN source_url TEXT NOT NULL DEFAULT '';
    CREATE TABLE dataspace_calls (kind TEXT NOT NULL, at REAL NOT NULL);
    CREATE INDEX dataspace_calls_by_time ON dataspace_calls (kind, at);
    """,
    """
    ALTER TABLE runs ADD COLUMN code_fp TEXT;
    ALTER TABLE runs ADD COLUMN metadata_fp TEXT;
    """,
    """
    ALTER TABLE dataspace_datasets ADD COLUMN republish INTEGER NOT NULL DEFAULT 0;
    """,
    """
    ALTER TABLE dataspace_resources ADD COLUMN columns_fp TEXT NOT NULL DEFAULT '';
    CREATE TABLE dataspace_dictionaries (
        scraper_id TEXT NOT NULL,
        dataset_key TEXT NOT NULL,
        file_name TEXT NOT NULL,
        resource_id TEXT,
        sha256 TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        name TEXT NOT NULL DEFAULT '',
        columns_fp TEXT NOT NULL DEFAULT '',
        upload_started_at TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (scraper_id, dataset_key, file_name)
    );
    """,
    """
    CREATE TABLE progress_snapshots (
        day TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        counts TEXT NOT NULL,
        counted_at TEXT NOT NULL
    );
    CREATE TABLE ledger_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    """
    ALTER TABLE runs ADD COLUMN trigger TEXT NOT NULL DEFAULT 'deploy';
    UPDATE runs SET trigger = 'button' WHERE reason = 'run by hand';
    """,
]


def open_ledger(path: Path) -> sqlite3.Connection:
    """Opens (creating if needed) the ledger at `path` with every migration applied."""
    path.parent.mkdir(parents=True, exist_ok=True)
    created = not path.exists()
    connection = sqlite3.connect(path, timeout=30, isolation_level=None)
    if created:
        path.chmod(0o600)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    _migrate(connection)
    return connection


@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """A transaction that holds the write lock from its start; rolls back on any error."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def _migrate(connection: sqlite3.Connection) -> None:
    with write_transaction(connection):
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            for statement in (part.strip() for part in script.split(";")):
                if statement:
                    connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")
