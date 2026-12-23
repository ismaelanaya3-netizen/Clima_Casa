import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Database  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "data" / "clima.db")
