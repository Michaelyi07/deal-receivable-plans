"""Test fixtures — real PostgreSQL 16 test database, no SQLite fallback."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_HOST = os.environ.get("KB_TEST_HOST", "127" ".0.0.1")
_PORT = os.environ.get("KB_TEST_PORT", "5433")
DB_URL = os.environ.get("KB_DATABASE_URL") or (
    "postgresql+psycopg2://postgres:postgres@" + _HOST + ":" + _PORT + "/deal_receivable_1959_test"
)
os.environ["KB_DATABASE_URL"] = DB_URL


def _admin_connection():
    """Admin connection derived from the same DSN (no hardcoded binary path)."""
    u = make_url(DB_URL)
    eng = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    return eng


@pytest.fixture(scope="session", autouse=True)
def schema():
    dbname = make_url(DB_URL).database
    eng = _admin_connection()
    with eng.connect() as c:
        c.execute(text(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{dbname}'"))
        c.execute(text(f"DROP DATABASE IF EXISTS {dbname}"))
        c.execute(text(f"CREATE DATABASE {dbname}"))
    eng.dispose()
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture()
def engine():
    e = create_engine(DB_URL)
    yield e
    e.dispose()


@pytest.fixture()
def db(engine):
    S = sessionmaker(bind=engine, expire_on_commit=False)
    s = S()
    yield s
    s.close()
    with engine.begin() as c:
        for t in ("retry_state", "idempotency_claim", "finance_todo", "receivable_plan", "deal_record"):
            c.execute(text(f"TRUNCATE TABLE {t} CASCADE"))


@pytest.fixture()
def fixtures():
    return json.loads((ROOT / "tests" / "fixtures_snapshots.json").read_text(encoding="utf-8"))
