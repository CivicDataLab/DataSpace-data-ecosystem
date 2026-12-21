"""
Snapshot comparison: the value must equal the JSON saved next to the test.

Set UPDATE_SNAPSHOTS=1 to (re)write a snapshot; review the diff before committing it.
"""

import json
import os
from pathlib import Path
from typing import Any


def assert_matches_snapshot(value: Any, path: Path) -> None:
    text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not path.exists():
        path.write_text(text, encoding="utf-8")
        if os.environ.get("UPDATE_SNAPSHOTS") != "1":
            raise AssertionError(
                f"snapshot {path.name} did not exist; written — review it and rerun"
            )
        return
    assert json.loads(text) == json.loads(path.read_text(encoding="utf-8")), (
        f"differs from {path.name}; set UPDATE_SNAPSHOTS=1 to rewrite after reviewing"
    )
