import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cds_runner.ledger.connection import open_ledger

NOW = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)


@pytest.fixture
def ledger(tmp_path: Path) -> sqlite3.Connection:
    return open_ledger(tmp_path / "ledger.db")
