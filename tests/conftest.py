import sys
from pathlib import Path

import pytest

# Ensure repo root is importable even if virtualenv isn't activated.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def anyio_backend():
    return "asyncio"
