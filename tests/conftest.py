"""Fixtures shared by the suite.

Two tracks, chosen by the environment:

* **PostgreSQL 16** when ``MATCH_TEST_DATABASE_URL`` points at a postgres DSN.
  The schema is built once per session by running the shipped Alembic
  migration against an emptied database, so the suite exercises the real DDL;
  each test then truncates ``match_pairing``.
* **In-memory SQLite** when no DSN is configured, so the suite still runs on a
  machine without a database server.  The same models, services and API run;
  only the DDL source differs (metadata instead of the migration).
"""
from __future__ import annotations

import os
from pathlib import Path

# Set before the application package is imported: ``app.main`` refuses to build
# an app without a signing key, which is exactly the fail-closed behaviour a
# missing key should have.  Tests that need the failure call ``create_app()``
# themselves after removing the variable.
os.environ["IDENTITY_SIGNING_KEY"] = "test-signing-key-2020-pairing-factor"
os.environ["IDENTITY_CLOCK_TOLERANCE_SECONDS"] = "300"

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import Base
from app.main import create_app
from app.match.api import get_session

REPO_ROOT = Path(__file__).resolve().parents[1]
PG_URL = os.environ.get("MATCH_TEST_DATABASE_URL", "").strip()
USE_PG = PG_URL.startswith("postgresql")


@pytest.fixture(scope="session")
def schema():
    """Build the schema exactly once, from the migration on PostgreSQL."""
    if not USE_PG:
        yield "sqlite"
        return
    engine = create_engine(PG_URL, future=True)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS match_pairing CASCADE"))
        connection.execute(text("DROP TABLE IF EXISTS alembic_version CASCADE"))
    engine.dispose()
    os.environ["MATCH_DATABASE_URL"] = PG_URL
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")
    yield "postgresql"


@pytest.fixture(scope="session")
def pg_engine(schema):
    """One pooled engine for the whole session; the tunnel makes new TCP costly."""
    if not USE_PG:
        yield None
        return
    eng = create_engine(PG_URL, future=True, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture()
def engine(schema, pg_engine):
    if USE_PG:
        with pg_engine.begin() as connection:
            connection.execute(text("TRUNCATE match_pairing"))
        yield pg_engine
        return
    eng = create_engine(
        "sqlite+pysqlite://",
        future=True,
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine) -> Session:
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with factory() as sess:
        yield sess


@pytest.fixture()
def api_client(session):
    """TestClient bound to the same session the test uses."""
    from fastapi.testclient import TestClient

    app = create_app()

    def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def db_backend(schema) -> str:
    return schema
