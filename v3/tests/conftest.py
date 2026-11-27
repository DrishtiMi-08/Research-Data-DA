"""Test setup.

Unit tests need nothing. Integration tests (fixture `integration`) run against
a real Postgres and Redis: start them with `docker compose up -d postgres redis`
(the dev override publishes them on 127.0.0.1:25432 / 26379). They use a
separate database, research_test, and Redis db 15, wiped before every test.
Without those services the integration tests are skipped, not failed.
"""

import os
import socket
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def _configure() -> tuple[str, str] | None:
    """Point DATABASE_URL/REDIS_URL at the test services *before* any app module
    is imported (db.py creates its engine at import time)."""
    from dotenv import dotenv_values

    db_url = os.environ.get("TEST_DATABASE_URL")
    if not db_url:
        password = dotenv_values(ROOT / ".env").get("POSTGRES_PASSWORD")
        if not password or not _port_open(25432):
            return None
        db_url = f"postgresql+psycopg://research:{quote(password, safe='')}@127.0.0.1:25432/research_test"
    redis_url = os.environ.get("TEST_REDIS_URL") or ("redis://127.0.0.1:26379/15" if _port_open(26379) else None)
    if not redis_url:
        return None
    os.environ["DATABASE_URL"] = db_url
    os.environ["REDIS_URL"] = redis_url
    return db_url, redis_url


_SERVICES = _configure()
_schema_ready = False


def _ensure_schema(db_url: str) -> None:
    global _schema_ready
    if _schema_ready:
        return
    from sqlalchemy import create_engine, text

    admin_url = db_url.rsplit("/", 1)[0] + "/research"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.execute(text("SELECT 1 FROM pg_database WHERE datname = 'research_test'")).scalar():
            conn.execute(text("CREATE DATABASE research_test"))
    admin.dispose()

    from db import engine
    from models import Base

    Base.metadata.drop_all(engine)  # always start from the current models
    Base.metadata.create_all(engine)
    _schema_ready = True


@pytest.fixture
def integration():
    if _SERVICES is None:
        pytest.skip("Postgres/Redis test services not reachable: run `docker compose up -d postgres redis` in v3/")
    db_url, _ = _SERVICES
    _ensure_schema(db_url)

    from sqlalchemy import text

    from db import engine
    from models import Base
    from security import redis_client

    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    redis_client().flushdb()
    yield
