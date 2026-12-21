import sqlite3
import threading
from pathlib import Path

import pytest

from cds_runner.ledger.connection import open_ledger
from cds_runner.ledger.meta import (
    DATASPACE_URL_KEY,
    LedgerBoundElsewhereError,
    bind_dataspace,
    get_meta,
    set_meta,
)

A = "https://dataspace-a.test"
B = "https://dataspace-b.test"


def test_a_fresh_ledger_binds_to_the_first_dataspace_it_is_used_with(
    ledger: sqlite3.Connection,
) -> None:
    bind_dataspace(ledger, A)
    bind_dataspace(ledger, A)

    assert get_meta(ledger, DATASPACE_URL_KEY) == A


def test_a_trailing_slash_is_not_a_different_dataspace(ledger: sqlite3.Connection) -> None:
    bind_dataspace(ledger, f"{A}/")

    bind_dataspace(ledger, A)

    assert get_meta(ledger, DATASPACE_URL_KEY) == A


def test_a_ledger_bound_to_one_dataspace_refuses_another_naming_both(
    ledger: sqlite3.Connection,
) -> None:
    bind_dataspace(ledger, A)

    with pytest.raises(LedgerBoundElsewhereError) as refused:
        bind_dataspace(ledger, B)

    message = str(refused.value)
    assert A in message and B in message
    assert "Pointing the server at another DataSpace" in message
    assert ".runs/ledger.db" in message
    assert get_meta(ledger, DATASPACE_URL_KEY) == A


def test_two_processes_binding_at_once_agree_on_one_dataspace(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    open_ledger(path).close()
    start = threading.Barrier(2)
    results: dict[str, str] = {}

    def bind(url: str) -> None:
        connection = open_ledger(path)
        start.wait()
        try:
            bind_dataspace(connection, url)
            results[url] = "bound"
        except LedgerBoundElsewhereError:
            results[url] = "refused"
        finally:
            connection.close()

    threads = [threading.Thread(target=bind, args=(url,)) for url in (A, B)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(results.values()) == ["bound", "refused"]
    winner = next(url for url, result in results.items() if result == "bound")
    assert get_meta(open_ledger(path), DATASPACE_URL_KEY) == winner


def test_meta_values_are_read_back_and_replaced(ledger: sqlite3.Connection) -> None:
    assert get_meta(ledger, "note") is None

    set_meta(ledger, "note", "one")
    set_meta(ledger, "note", "two")

    assert get_meta(ledger, "note") == "two"


def test_a_refused_sign_in_is_remembered_until_a_sign_in_succeeds(
    ledger: sqlite3.Connection,
) -> None:
    from datetime import UTC, datetime

    from cds_runner.ledger.meta import (
        clear_sign_in_refused,
        note_sign_in_refused,
        sign_in_refused_since,
    )

    at = datetime(2026, 11, 3, 1, 0, tzinfo=UTC)
    assert sign_in_refused_since(ledger) is None

    note_sign_in_refused(ledger, at)
    note_sign_in_refused(ledger, at.replace(hour=5))

    assert sign_in_refused_since(ledger) == at
    clear_sign_in_refused(ledger)
    assert sign_in_refused_since(ledger) is None
