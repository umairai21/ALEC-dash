"""Shared test database.

Everything happens in a temporary schema inside one transaction that is rolled
back, so the real tables are never touched.
"""

import importlib.util
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from solar.config import ConfigError, get_settings
from solar.db.models import SCHEMA, metadata
from solar.db.store import make_engine

TEST_SCHEMA = "solar_test"


def analytics_views() -> list[str]:
    path = Path(__file__).parent.parent / "migrations" / "versions" / "0002_analytics.py"
    spec = importlib.util.spec_from_file_location("analytics_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.VIEWS


@pytest.fixture
def conn():
    try:
        connection = make_engine(get_settings().database_url).connect()
    except (ConfigError, OperationalError):
        pytest.skip("local database not available")
    with connection:
        connection = connection.execution_options(schema_translate_map={SCHEMA: TEST_SCHEMA})
        connection.execute(text(f"CREATE SCHEMA {TEST_SCHEMA}"))
        connection.execute(text(f"SET LOCAL search_path TO {TEST_SCHEMA}"))
        metadata.create_all(connection)
        for statement in analytics_views():
            connection.execute(text(statement))
        yield connection
        connection.rollback()


@pytest.fixture
def engine(conn):
    """Stands in for a real engine, but keeps all work in the test transaction."""
    class TestEngine:
        @contextmanager
        def begin(self):
            yield conn
    return TestEngine()
