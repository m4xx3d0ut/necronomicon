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

try:
    from server import db as dbmod  # noqa: E402
except ModuleNotFoundError as exc:  # pragma: no cover - minimal PBX test env
    if exc.name not in {"sqlalchemy", "psycopg"}:
        raise
    dbmod = None

TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="codex-test-db-"))
TEST_DB_PATH = TEST_DB_DIR / "test.db"
os.environ["DB_PATH"] = str(TEST_DB_PATH)
# Default to the lightweight echo provider in tests to avoid external Codex calls.
os.environ["PROVIDER"] = "echo"
# Relax integration preflight checks during unit tests.
os.environ["SKIP_REQUIRED_TEST_CHECKS"] = "1"


if dbmod is not None:
    dbmod.set_db_path(TEST_DB_PATH)
    dbmod.init_db()


@atexit.register
def _cleanup_test_db():
    shutil.rmtree(TEST_DB_DIR, ignore_errors=True)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def _reset_tasks_between_tests():
    if dbmod is None:
        yield
        return
    # Reset DB to the shared test file and clear volatile tables between tests.
    dbmod.set_db_path(TEST_DB_PATH)
    dbmod.init_db()
    dbmod.ensure_default_agents()
    dbmod.clear_all_tasks()
    dbmod.clear_all_history()
    yield
