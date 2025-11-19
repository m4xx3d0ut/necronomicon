import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server import db as dbmod  # noqa: E402

TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="codex-test-db-"))
TEST_DB_PATH = TEST_DB_DIR / "test.db"
os.environ["DB_PATH"] = str(TEST_DB_PATH)


dbmod.set_db_path(TEST_DB_PATH)
dbmod.init_db()


@atexit.register
def _cleanup_test_db():
    shutil.rmtree(TEST_DB_DIR, ignore_errors=True)


@pytest.fixture
def anyio_backend():
    return "asyncio"
