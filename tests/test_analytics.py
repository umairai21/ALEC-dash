"""Checks the analytics views with small, hand-made data."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from solar.db.models import daily_totals, devices, measurements, sites
from solar.db.store import upsert

DUBAI = ZoneInfo("Asia/Dubai")
TODAY = datetime.now(DUBAI).date()


def add_site(conn, key="AAAAA", **extra):
    upsert(conn, sites, [{"source": "vcom", "system_key": key, "name": key, "kwp": 100.0,
                          "timezone": "Asia/Dubai", "interval_seconds": 300, "tariff": 0.5,
                          "latitude": 25.0, "longitude": 55.1} | extra])


def add_days(conn, name, values, key="AAAAA"):
    """values[0] is yesterday, values[1] the day before, and so on."""
    upsert(conn, daily_totals, [
        {"source": "vcom", "system_key": key, "abbreviation": name,
         "day": TODAY - timedelta(days=age), "value": value}
        for age, value in enumerate(values, start=1)])


def add_readings(conn, device, abbreviation, value, start, count):
    upsert(conn, measurements, [
        {"source": "vcom", "system_key": "AAAAA", "device_id": device,
         "abbreviation": abbreviation, "resolution": "interval", "value": value,
         "timestamp_utc": start + timedelta(minutes=5 * n)} for n in range(count)])


def refresh(conn):
    for view in ("inverter_daily", "site_readings_daily", "site_daily"):
        conn.execute(text(f"REFRESH MATERIALIZED VIEW {view}"))


def alert_kinds(conn):
    return set(conn.execute(text("SELECT kind FROM alerts")).scalars())


def test_lost_energy_compares_with_the_normal_day(conn):
    add_site(conn)
    add_days(conn, "SAT_IRRADIATION", [5000] * 40)
    add_days(conn, "E_Z_EVU", [200, 380] + [400] * 38)  # half output, then 5% low
    refresh(conn)
    rows = conn.execute(text("SELECT expected_kwh, lost_kwh, lost_aed FROM site_losses "
                             "ORDER BY day DESC LIMIT 2")).all()
    assert rows[0] == pytest.approx((400, 200, 100))
    assert rows[1] == pytest.approx((400, 0, 0))  # small differences don't count
    assert "Low output" in alert_kinds(conn)


def test_impossible_pr_flags_the_sensor(conn):
    add_site(conn)
    add_days(conn, "E_Z_EVU", [400] * 3)
    add_days(conn, "PR", [209] * 3)
    refresh(conn)
    assert alert_kinds(conn) >= {"Suspect sunlight sensor"}


def test_silent_and_weak_inverters(conn):
    add_site(conn)
    upsert(conn, devices, [{"source": "vcom", "system_key": "AAAAA", "device_id": name,
                            "type": "inverter", "name": name, "kwp": 50.0}
                           for name in ("good", "good2", "weak", "silent")])
    for age in range(1, 8):
        start = datetime.combine(TODAY - timedelta(days=age), time(), DUBAI)
        add_readings(conn, "system", "E_Z_EVU", 1, start, 288)
        for device, energy in (("good", 1.0), ("good2", 1.0), ("weak", 0.5)):
            add_readings(conn, device, "E_INT", energy, start, 288)
            add_readings(conn, device, "P_AC", 1000, start, 288)
    refresh(conn)
    status = dict(conn.execute(text("SELECT name, status FROM inverter_performance")).all())
    assert status == {"good": "OK", "good2": "OK", "weak": "Low", "silent": "No data"}
    completeness = conn.execute(text("SELECT count(*) FROM site_readings_daily "
                                     "WHERE energy_readings = 288")).scalar_one()
    assert completeness == 7  # a Dubai day is not split at UTC midnight


def test_inverter_that_returned_today_is_not_reported_as_silent(conn):
    add_site(conn)
    upsert(conn, devices, [{"source": "vcom", "system_key": "AAAAA", "device_id": "Id1",
                            "type": "inverter", "name": "Id1", "kwp": 50.0}])
    midnight = datetime.combine(TODAY, time(), DUBAI)
    add_readings(conn, "system", "E_Z_EVU", 1, midnight - timedelta(days=1), 288)
    add_readings(conn, "Id1", "E_INT", 1, midnight, 1)
    refresh(conn)
    assert conn.execute(text("SELECT status FROM inverter_performance")).scalar_one() == "Back today"
    assert "Inverter not reporting" not in alert_kinds(conn)


def test_zero_output_in_sunshine(conn):
    now = datetime.now(DUBAI).replace(second=0, microsecond=0)
    add_site(conn, last_data_at=now, checked_at=now)
    start = now - timedelta(minutes=40)
    add_readings(conn, "system", "E_Z_EVU", 0, start, 8)
    add_readings(conn, "system", "G_M0", 600, start, 8)
    assert "Site at zero" in alert_kinds(conn)


def test_site_status_depends_on_data_age_and_on_the_collector(conn):
    now = datetime.now(DUBAI)
    for key, age, checked in (("ONLIN", 5, 1), ("DELAY", 60, 1), ("OFFLI", 600, 1),
                              ("STALE", 5, 60)):
        add_site(conn, key, last_data_at=now - timedelta(minutes=age),
                 checked_at=now - timedelta(minutes=checked))
    status = dict(conn.execute(text("SELECT system_key, status FROM site_now")).all())
    assert status == {"ONLIN": "Online", "DELAY": "Delayed", "OFFLI": "Offline",
                      "STALE": "Unknown"}


@pytest.mark.parametrize("moment, low, high", [
    ("2026-06-21 12:20+04", 85, 90), ("2026-12-21 12:20+04", 40, 43), ("2026-12-21 00:00+04", -90, 0)])
def test_sun_elevation_in_dubai(conn, moment, low, high):
    value = conn.execute(text("SELECT sun_elevation(CAST(:moment AS timestamptz), 25.0, 55.1)"),
                         {"moment": moment}).scalar_one()
    assert low < value < high
