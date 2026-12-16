"""Database tests on real PostgreSQL.

Everything happens in a temporary schema inside one transaction that is rolled
back, so the real tables are never touched.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from solar.config import ConfigError, get_settings
from solar.db.models import SCHEMA, api_usage_log, measurements, metadata, sites
from solar.db.store import log_api_usage, make_engine, upsert

TEST_SCHEMA = "solar_test"


@pytest.fixture
def conn():
    try:
        connection = make_engine(get_settings().database_url).connect()
    except (ConfigError, OperationalError):
        pytest.skip("local database not available")
    with connection:
        connection = connection.execution_options(schema_translate_map={SCHEMA: TEST_SCHEMA})
        connection.execute(text(f"CREATE SCHEMA {TEST_SCHEMA}"))
        metadata.create_all(connection)
        upsert(connection, sites, [{"source": "vcom", "system_key": "ABCDE", "name": "Test",
                                    "timezone": "Asia/Dubai"}])
        yield connection
        connection.rollback()


def row(value, minute=0, device="system"):
    return {"source": "vcom", "system_key": "ABCDE", "device_id": device,
            "abbreviation": "E_Z_EVU", "resolution": "interval", "value": value,
            "timestamp_utc": datetime(2026, 12, 15, 8, minute, tzinfo=timezone.utc)}


def test_upsert_updates_instead_of_duplicating(conn):
    upsert(conn, measurements, [row(1.0), row(2.0, minute=5)])
    upsert(conn, measurements, [row(9.0)])
    values = conn.execute(select(measurements.c.value).order_by(measurements.c.timestamp_utc))
    assert values.scalars().all() == [9.0, 2.0]


def test_duplicates_in_one_batch_keep_the_last(conn):
    assert upsert(conn, measurements, [row(1.0), row(3.0)]) == 1
    assert conn.execute(select(measurements.c.value)).scalar_one() == 3.0


def test_more_rows_than_one_batch(conn):
    assert upsert(conn, measurements, [row(1.0, device=f"Id{n}") for n in range(4_500)]) == 4_500
    assert conn.execute(select(func.count()).select_from(measurements)).scalar_one() == 4_500


def test_times_come_back_as_utc(conn):
    upsert(conn, measurements, [row(1.0)])
    stored = conn.execute(select(measurements.c.timestamp_utc)).scalar_one()
    assert stored == datetime(2026, 12, 15, 8, tzinfo=timezone.utc)
    assert stored.utcoffset() == timedelta(0)


def test_api_usage_adds_up(conn):
    log_api_usage(conn, "vcom", 5, 100_000, 900)
    log_api_usage(conn, "vcom", 3, 100_000, 890)
    usage = conn.execute(select(api_usage_log)).one()
    assert (usage.calls_made, usage.remaining_day) == (8, 890)
