"""Pytest fixtures: isolated temporary SQLite database seeded with the full dataset."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Configure isolated temp DB BEFORE importing app modules
_tmp_db = tempfile.NamedTemporaryFile(prefix="twiggy_test_", suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{Path(_tmp_db.name).as_posix()}"
os.environ["AUTO_SEED"] = "true"
os.environ["ENFORCE_OPEN_HOURS"] = "false"
os.environ["SIMULATOR_SPEED"] = "1.0"

import pytest
import pytest_asyncio

from app.db.session import AsyncSessionLocal, init_db
from scripts.seed import seed_database


@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_test_db():
    await init_db()
    async with AsyncSessionLocal() as db:
        await seed_database(db)
    yield
    try:
        os.remove(_tmp_db.name)
    except OSError:
        pass


@pytest_asyncio.fixture
async def db():
    async with AsyncSessionLocal() as session:
        yield session
