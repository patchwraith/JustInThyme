from pathlib import Path

import pytest

from app.database import connection


@pytest.fixture(autouse=True)
def database_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep tests away from the developer's persistent database."""
    directory = tmp_path / ".pgdata"
    monkeypatch.setattr(connection, "DATA_DIR", directory)
    return directory
