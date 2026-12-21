"""
Small facts about the ledger itself, one text value per key in `ledger_meta`.

The main one is which DataSpace the ledger belongs to. The dataset and resource ids it holds
exist only on the DataSpace they were created on, so sending with them to another would edit
the wrong datasets or fail in confusing ways. bind_dataspace() records DATASPACE_URL the first
time something live uses the ledger (an upload, `cds ledger rebuild`, `cds progress`) and
refuses any other URL from then on. A trailing slash doesn't make a URL different. Binding
inserts and compares in one write transaction, so two processes binding at once agree.

The other is the sign-in stop: when Keycloak refuses the account's password, the time is kept
(the first refusal's) until a sign-in succeeds, and nothing scheduled is queued meanwhile, so
scheduled runs never keep sending a wrong password until Keycloak locks the account.
"""

import sqlite3
from datetime import datetime

from cds_runner.ledger.connection import write_transaction
from cds_runner.ledger.times import from_text, to_text

DATASPACE_URL_KEY = "dataspace_url"
SIGN_IN_REFUSED_KEY = "sign_in_refused_at"


class LedgerBoundElsewhereError(Exception):
    """The ledger's ids belong to another DataSpace than DATASPACE_URL."""

    def __init__(self, bound: str, wanted: str) -> None:
        super().__init__(
            f"this ledger's ids belong to the DataSpace at {bound}, but DATASPACE_URL is "
            f'{wanted}. On the server, follow docs/runbook.md, "Pointing the server at another '
            'DataSpace"; on a laptop, move .runs/ledger.db (or CDS_LEDGER_PATH) aside and run '
            "again"
        )
        self.bound, self.wanted = bound, wanted


def bind_dataspace(connection: sqlite3.Connection, url: str) -> None:
    """Records `url` as the ledger's DataSpace if it has none; refuses a different one."""
    wanted = url.rstrip("/")
    if not wanted:
        raise ValueError("no DataSpace URL to bind the ledger to")
    with write_transaction(connection):
        connection.execute(
            "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES (?, ?)",
            (DATASPACE_URL_KEY, wanted),
        )
        bound = get_meta(connection, DATASPACE_URL_KEY)
    if bound != wanted:
        raise LedgerBoundElsewhereError(str(bound), wanted)


def bound_elsewhere(connection: sqlite3.Connection, url: str) -> str | None:
    """The other DataSpace this ledger belongs to, or None (bound to `url`, or not yet bound).
    Reads only: it never binds."""
    bound = get_meta(connection, DATASPACE_URL_KEY)
    return bound if bound is not None and bound != url.rstrip("/") else None


def get_meta(connection: sqlite3.Connection, key: str) -> str | None:
    row = connection.execute("SELECT value FROM ledger_meta WHERE key = ?", (key,)).fetchone()
    return str(row[0]) if row is not None else None


def set_meta(connection: sqlite3.Connection, key: str, value: str) -> None:
    connection.execute(
        "INSERT INTO ledger_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def note_sign_in_refused(connection: sqlite3.Connection, now: datetime) -> None:
    """Remembers that Keycloak refused the password, keeping the first refusal's time."""
    connection.execute(
        "INSERT OR IGNORE INTO ledger_meta (key, value) VALUES (?, ?)",
        (SIGN_IN_REFUSED_KEY, to_text(now)),
    )


def clear_sign_in_refused(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM ledger_meta WHERE key = ?", (SIGN_IN_REFUSED_KEY,))


def sign_in_refused_since(connection: sqlite3.Connection) -> datetime | None:
    value = get_meta(connection, SIGN_IN_REFUSED_KEY)
    return from_text(value) if value is not None else None
