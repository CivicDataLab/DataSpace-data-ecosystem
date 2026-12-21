from collections.abc import Iterator
from pathlib import Path

import pytest

from cds_bulk import settings


@pytest.fixture(autouse=True)
def never_the_real_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test reads the .env in the repository: it holds a real account."""
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / "no.env")
    settings.get_settings.cache_clear()
    yield
    settings.get_settings.cache_clear()
