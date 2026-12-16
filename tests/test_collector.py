"""Collector tests: a fake VCOM client and the temporary test database."""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from solar.collector import Collector
from solar.config import ConfigError, Settings, read_tariffs
from solar.db.models import daily_totals, ingestion_runs, measurements, sites
from solar.db.store import upsert
from solar.vcom.client import DailyBudgetReached, VcomError

NOW = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)  # 12:00 in Dubai


class FakeClient:
    calls_made, limit_day, remaining_day = 0, 100_000, 90_000

    def __init__(self):
        self.bulk_calls = []
        self.errors = {}  # site key: error to raise

    def get(self, path, **params):
        self.calls_made += 1
        key = path.split("/")[1]
        if path.endswith("bulk/measurements"):
            self.bulk_calls.append((key, params["from_"], params["to"]))
            if key in self.errors:
                raise self.errors[key]
            return {"basics": {params["from_"]: {"E_Z_EVU": 5.0, "INTERVAL": 300}},
                    "inverters": None}
        if path.endswith("last-data-input"):
            return {"timestamp": "2026-12-16T07:58:00+00:00"}
        if "systems/abbreviations/" in path:
            name = path.split("/")[2]
            return [{"systemKey": key, name: [
                {"timestamp": "2026-12-15T00:00:00+04:00", "value": 7.0},
                {"timestamp": "2026-12-16T00:00:00+04:00", "value": None}]}
                for key in ("AAAAA", "NOTOURS")]
        if path.endswith("satellite/irradiance"):
            return [{"timestamp": "2026-12-15T00:00:00+04:00", "value": 4000.0}]
        raise AssertionError(f"unexpected call: {path}")


@pytest.fixture
def setup(conn, engine):
    upsert(conn, sites, [{"source": "vcom", "system_key": key, "name": key, "kwp": 100,
                          "timezone": "Asia/Dubai"} for key in ("AAAAA", "BBBBB")])
    client = FakeClient()
    settings = Settings("key", "user", "secret", "db")
    return conn, client, Collector(client, engine, settings, now=lambda: NOW)


def test_backfill_uses_whole_local_days_and_can_resume(setup):
    conn, client, collector = setup
    collector.backfill(2)
    assert client.bulk_calls[:2] == [
        ("AAAAA", "2026-12-15T00:00:00+04:00", "2026-12-15T23:59:59+04:00"),
        ("AAAAA", "2026-12-14T00:00:00+04:00", "2026-12-14T23:59:59+04:00")]
    assert len(client.bulk_calls) == 4
    collector.backfill(3)  # only the third day is new
    assert len(client.bulk_calls) == 6
    assert conn.execute(select(sites.c.interval_seconds)).scalars().all() == [300, 300]


def test_one_failing_site_does_not_stop_the_others(setup):
    conn, client, collector = setup
    client.errors["AAAAA"] = VcomError("AAAAA: not available")
    collector.backfill(1)
    runs = conn.execute(select(ingestion_runs.c.system_key, ingestion_runs.c.status)).all()
    assert sorted(map(tuple, runs)) == [("AAAAA", "failed"), ("BBBBB", "ok")]
    client.errors.clear()
    collector.backfill(1)  # the failed day is tried again
    assert [call[0] for call in client.bulk_calls] == ["AAAAA", "BBBBB", "AAAAA"]


def test_used_up_quota_stops_everything(setup):
    _, client, collector = setup
    client.errors["AAAAA"] = DailyBudgetReached("stop")
    with pytest.raises(DailyBudgetReached):
        collector.backfill(1)
    assert len(client.bulk_calls) == 1


def test_live_update_reads_the_last_hour(setup):
    conn, client, collector = setup
    collector.update_live()
    assert client.bulk_calls[0] == ("AAAAA", "2026-12-16T11:00:00+04:00",
                                    "2026-12-16T12:00:00+04:00")
    assert conn.execute(select(sites.c.last_data_at)).scalars().first() == NOW - timedelta(minutes=2)


def test_live_update_fills_the_gap_after_a_break(setup):
    conn, client, collector = setup
    conn.execute(ingestion_runs.insert().values(
        source="vcom", job="live", system_key="AAAAA", status="ok",
        range_start=NOW - timedelta(hours=31), range_end=NOW - timedelta(hours=30)))
    collector.update_live()
    calls = [call[1:] for call in client.bulk_calls if call[0] == "AAAAA"]
    assert calls == [("2026-12-15T05:00:00+04:00", "2026-12-16T05:00:00+04:00"),
                     ("2026-12-16T05:00:00+04:00", "2026-12-16T12:00:00+04:00")]


def test_loading_twice_does_not_duplicate(setup):
    conn, _, collector = setup
    collector.recheck(1)
    collector.recheck(1)
    assert len(conn.execute(select(measurements)).all()) == 2  # one per site


def test_daily_totals_use_the_local_date_and_skip_missing_values(setup):
    conn, _, collector = setup
    collector.update_daily(date(2026, 12, 15), date(2026, 12, 16))
    rows = conn.execute(select(daily_totals.c.day, daily_totals.c.value).where(
        daily_totals.c.system_key == "AAAAA", daily_totals.c.abbreviation == "E_Z_EVU")).all()
    assert [tuple(row) for row in rows] == [(date(2026, 12, 15), 7.0)]


def test_daily_totals_catch_up_after_a_long_break(setup, monkeypatch):
    conn, _, collector = setup
    upsert(conn, daily_totals, [{"source": "vcom", "system_key": "AAAAA", "value": 1.0,
                                 "abbreviation": "E_Z_EVU", "day": date(2026, 11, 20)}])
    spans = []
    monkeypatch.setattr(collector, "update_daily", lambda start, end: spans.append((start, end)))
    collector.update_recent_daily()
    assert spans == [(date(2026, 11, 17), date(2026, 12, 16))]


def test_read_tariffs():
    assert read_tariffs("XQ573:0.44, 8UUKU:0.4") == {"XQ573": 0.44, "8UUKU": 0.4}
    assert read_tariffs("") == {}
    with pytest.raises(ConfigError):
        read_tariffs("0.44")
