"""Reads the database for the dashboard and puts values into readable form.

The dashboard only reads from our own database, never from VCOM.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import text

from solar.config import get_settings
from solar.db.store import make_engine

TIMEZONE = "Asia/Dubai"
REFRESH_SECONDS = 60
ALL_SITES = "All sites"


@st.cache_resource
def engine():
    return make_engine(get_settings().database_url)


@st.cache_data(ttl=REFRESH_SECONDS - 5, show_spinner=False)
def query(sql: str, **params) -> pd.DataFrame:
    """Run a read-only query. Times are converted to Dubai time."""
    with engine().connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        result = conn.execute(text(sql), params)
        data = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
    for column in data.columns:
        if isinstance(data[column].dtype, pd.DatetimeTZDtype):
            # Drop the offset afterwards, or the browser would shift to its own zone.
            data[column] = data[column].dt.tz_convert(TIMEZONE).dt.tz_localize(None)
        elif column in ("day", "month"):
            data[column] = pd.to_datetime(data[column])
        elif column in ("name", "site_name"):
            data[column] = data[column].map(site_label)
        elif column in ("device", "inverter"):
            data[column] = data[column].map(inverter_label)
    return data


# --- Names and numbers -------------------------------------------------------

def site_label(name: str) -> str:
    """'ALEC LABOUR CAMP12 501 Kwp Solar Plant' becomes 'ALEC Labour Camp 12'."""
    name = re.sub(r"-?\s*\d+(\.\d+)?\s*kwp", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\s*solar plant\s*$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"(?<=[A-Za-z])(?=\d)", " ", name)
    short = {"ALEC", "DIC", "LINQ", "AJI"}
    return " ".join(word if word in short else word.capitalize() for word in name.split())


def inverter_label(name: str | None) -> str | None:
    """'INVERTER01(SunGrow SG50CX )' becomes 'INVERTER01'."""
    return re.sub(r"\s*\(.*?\)", "", name).strip() if isinstance(name, str) else None


def number(value, unit: str = "", digits: int = 0) -> str:
    return "–" if pd.isna(value) else f"{value:,.{digits}f} {unit}".strip()


def energy(kwh) -> str:
    if pd.isna(kwh):
        return "–"
    if kwh < 10_000:
        return number(kwh, "kWh")
    return number(kwh / 1000, "MWh", 1) if kwh < 1_000_000 else number(kwh / 1e6, "GWh", 2)


def age(minutes) -> str:
    if pd.isna(minutes):
        return "never"
    if minutes < 1:
        return "just now"
    if minutes < 120:
        return f"{minutes:.0f} min ago"
    return f"{minutes / 60:.0f} hours ago" if minutes < 2880 else f"{minutes / 1440:.0f} days ago"


# --- Time periods ------------------------------------------------------------

def today() -> date:
    return datetime.now(ZoneInfo(TIMEZONE)).date()


@dataclass(frozen=True)
class Period:
    """Both days are included. The 'before' days are a fair period to compare with."""
    label: str
    start: date
    end: date
    before_start: date | None = None
    before_end: date | None = None
    before_label: str = ""

    @property
    def is_one_day(self) -> bool:
        return self.start == self.end


PERIODS = ["Today", "Yesterday", "Last 7 days", "Last 30 days", "Last 90 days", "This month",
           "Last month", "This year", "Last 12 months", "All time", "Choose dates"]


def make_period(label: str, dates: tuple[date, ...] = ()) -> Period:
    now = today()
    yesterday = now - timedelta(days=1)
    month = now.replace(day=1)
    last_month_end = month - timedelta(days=1)
    last_month = last_month_end.replace(day=1)
    if label == "Today":
        return Period(label, now, now, yesterday, yesterday, "vs yesterday at this time")
    if label == "Yesterday":
        before = yesterday - timedelta(days=1)
        return Period(label, yesterday, yesterday, before, before, "vs the day before")
    if label == "This month":
        return Period(label, month, now, last_month,
                      min(last_month + (yesterday - month), last_month_end),
                      "vs the same days last month")
    if label == "Last month":
        before_end = last_month - timedelta(days=1)
        return Period(label, last_month, last_month_end, before_end.replace(day=1), before_end,
                      "vs the month before")
    if label == "This year":
        start = date(now.year, 1, 1)
        return Period(label, start, now, date(now.year - 1, 1, 1),
                      (pd.Timestamp(yesterday) - pd.DateOffset(years=1)).date(),
                      "vs the same days last year")
    if label == "All time":
        return Period(label, date(2000, 1, 1), now)
    if label == "Choose dates" and dates:
        start, end = dates[0], dates[-1]
    else:
        days = {"Last 7 days": 7, "Last 90 days": 90, "Last 12 months": 365}.get(label, 30)
        start, end = now - timedelta(days=days), yesterday
    length = end - start + timedelta(days=1)
    return Period(label, start, end, start - length, start - timedelta(days=1),
                  "vs the period before")


# --- Queries used on several pages -------------------------------------------

def get_sites() -> pd.DataFrame:
    return query("SELECT * FROM site_now ORDER BY kwp DESC")


def get_alerts() -> pd.DataFrame:
    return query("SELECT * FROM alerts ORDER BY severity, site_name, kind, device")


def site_key(sites: pd.DataFrame, name: str) -> str:
    """The VCOM key of a site, or '' for all sites."""
    return "" if name == ALL_SITES else sites.loc[sites["name"] == name, "system_key"].iloc[0]


def finished_days(start: date, end: date, key: str) -> pd.DataFrame:
    """One row with the totals of all finished days in the range."""
    return query("""
        SELECT sum(d.energy_kwh) AS kwh, sum(d.saved_aed) AS aed, sum(d.co2_kg) AS co2,
               sum(l.energy_kwh) AS compared_kwh, sum(l.expected_kwh) AS expected_kwh,
               sum(l.lost_kwh) AS lost_kwh, count(DISTINCT d.day) AS days
        FROM site_daily d LEFT JOIN site_losses l USING (source, system_key, day)
        WHERE d.day BETWEEN :start AND :end AND (:key = '' OR d.system_key = :key)""",
                 start=start, end=end, key=key)


def energy_by_this_time_yesterday(key: str) -> float | None:
    return query("""
        SELECT sum(m.value) AS kwh FROM measurements m JOIN sites s USING (source, system_key)
        WHERE m.abbreviation = 'E_Z_EVU' AND m.device_id = 'system' AND m.resolution = 'interval'
          AND (:key = '' OR m.system_key = :key)
          AND m.timestamp_utc >= (date_trunc('day', now() AT TIME ZONE s.timezone)
                                  - interval '1 day') AT TIME ZONE s.timezone
          AND m.timestamp_utc <= s.last_data_at - interval '1 day'""", key=key)["kwh"].iloc[0]


@dataclass(frozen=True)
class Totals:
    kwh: float
    aed: float | None
    co2_kg: float
    expected_pct: float | None  # finished days only
    lost_kwh: float | None
    change_pct: float | None  # against the period before


def period_totals(period: Period, sites: pd.DataFrame, key: str) -> Totals:
    chosen = sites if not key else sites[sites["system_key"] == key]
    done = finished_days(period.start, period.end, key).iloc[0]
    kwh, aed, co2 = (0 if pd.isna(done[name]) else done[name] for name in ("kwh", "aed", "co2"))
    finished_kwh = kwh
    if period.end >= today():  # add today's live figures
        live = chosen["today_kwh"].sum()
        kwh += live
        aed += (chosen["today_kwh"] * chosen["tariff"]).sum()
        past = chosen["lifetime_kwh"].sum() - live
        co2 += live * chosen["lifetime_co2_kg"].sum() / past if past else 0

    before = None
    if period.label == "Today":
        before, finished_kwh = energy_by_this_time_yesterday(key), kwh
    elif period.before_end and period.before_end >= period.before_start:
        before = finished_days(period.before_start, period.before_end, key)["kwh"].iloc[0]
    has_before = before is not None and not pd.isna(before) and before > 0 and finished_kwh > 0
    has_expected = not pd.isna(done["expected_kwh"]) and done["expected_kwh"] > 0
    return Totals(
        kwh=kwh, aed=aed if chosen["tariff"].notna().any() else None, co2_kg=co2,
        expected_pct=100 * done["compared_kwh"] / done["expected_kwh"] if has_expected else None,
        lost_kwh=done["lost_kwh"] if has_expected else None,
        change_pct=100 * (finished_kwh / before - 1) if has_before else None)


def power_curve(day: date, key: str) -> pd.DataFrame:
    """Power in kW every 15 minutes, added up over the chosen sites."""
    data = query("""
        SELECT time, sum(kw) AS kw FROM (
            SELECT to_timestamp(floor(extract(epoch FROM m.timestamp_utc) / 900) * 900) AS time,
                   m.system_key, avg(m.value * 3600 / s.interval_seconds) AS kw
            FROM measurements m JOIN sites s USING (source, system_key)
            WHERE m.abbreviation = 'E_Z_EVU' AND m.device_id = 'system'
              AND m.resolution = 'interval' AND (:key = '' OR m.system_key = :key)
              AND m.timestamp_utc >= CAST(:day AS timestamp) AT TIME ZONE s.timezone
              AND m.timestamp_utc < (CAST(:day AS timestamp) + interval '1 day')
                                    AT TIME ZONE s.timezone
            GROUP BY 1, 2) AS per_site
        GROUP BY 1 ORDER BY 1""", day=str(day), key=key)
    if day == today() and len(data):
        # The newest quarter hours are incomplete until every site has reported.
        data = data[data["time"] < pd.Timestamp.now(TIMEZONE).tz_localize(None)
                    - pd.Timedelta(minutes=40)]
    return data


def sunlight_curve(day: date, key: str) -> pd.DataFrame:
    return query("""
        SELECT m.timestamp_utc AS time, m.value AS sunlight
        FROM measurements m JOIN sites s USING (source, system_key)
        WHERE m.abbreviation = 'G_M0' AND m.device_id = 'system' AND m.resolution = 'interval'
          AND m.system_key = :key
          AND m.timestamp_utc >= CAST(:day AS timestamp) AT TIME ZONE s.timezone
          AND m.timestamp_utc < (CAST(:day AS timestamp) + interval '1 day') AT TIME ZONE s.timezone
        ORDER BY 1""", day=str(day), key=key)


def energy_history(period: Period, key: str) -> tuple[pd.DataFrame, str]:
    """Actual and expected energy per day, month or year, and the date format to show."""
    days = (period.end - period.start).days + 1
    group, label = ("day", "%d %b") if days <= 62 else ("month", "%b %Y")
    if period.label == "All time":
        group, label = "year", "%Y"
    data = query("""
        SELECT date_trunc(:group, d.day::timestamp) AS time, sum(d.energy_kwh) AS actual,
               CASE WHEN count(l.expected_kwh) = count(*) THEN sum(l.expected_kwh) END AS expected
        FROM site_daily d LEFT JOIN site_losses l USING (source, system_key, day)
        WHERE d.day BETWEEN :start AND :end AND (:key = '' OR d.system_key = :key)
        GROUP BY 1 ORDER BY 1""", group=group, start=period.start, end=period.end, key=key)
    return data, label


def year_comparison(key: str) -> pd.DataFrame:
    """Energy in the last 12 finished months, and in the same months a year earlier."""
    return query("""
        WITH months AS (
            SELECT generate_series(date_trunc('month', current_date) - interval '12 months',
                                   date_trunc('month', current_date) - interval '1 month',
                                   interval '1 month')::timestamp AS time)
        SELECT m.time, sum(d.energy_kwh) FILTER (WHERE d.day >= m.time) AS latest,
               sum(d.energy_kwh) FILTER (WHERE d.day < m.time) AS before
        FROM months m LEFT JOIN site_daily d
          ON (:key = '' OR d.system_key = :key)
         AND date_trunc('month', d.day::timestamp) IN (m.time, m.time - interval '1 year')
        GROUP BY 1 ORDER BY 1""", key=key)


def inverter_days(key: str) -> pd.DataFrame:
    """kWh per kWp of each inverter on each of the last 90 finished days. 0 = no energy."""
    return query("""
        SELECT s.name, d.name AS inverter, t.day,
               coalesce(i.energy_kwh, 0) / nullif(d.kwp, 0) AS yield
        FROM devices d JOIN sites s USING (source, system_key)
        JOIN site_daily t ON t.source = d.source AND t.system_key = d.system_key
                         AND t.day >= current_date - 90
        LEFT JOIN inverter_daily i ON i.source = d.source AND i.system_key = d.system_key
                                  AND i.device_id = d.device_id AND i.day = t.day
        WHERE d.type = 'inverter' AND (:key = '' OR d.system_key = :key)
        ORDER BY s.kwp DESC, d.name, t.day""", key=key)


def weekly_output(key: str) -> pd.DataFrame:
    """Energy of each full week in the last year, as a % of normal for the same sunlight."""
    return query("""
        SELECT l.name, date_trunc('week', l.day::timestamp) AS time,
               100 * sum(l.energy_kwh) / nullif(sum(l.expected_kwh), 0) AS output
        FROM site_losses l
        WHERE l.day >= date_trunc('week', current_date) - interval '52 weeks'
          AND l.day < date_trunc('week', current_date)
          AND (:key = '' OR l.system_key = :key)
        GROUP BY 1, 2 HAVING count(*) >= 5 ORDER BY 1, 2""", key=key)


# --- Queries behind the drill-downs and explanations -------------------------

def locations() -> pd.DataFrame:
    return query("SELECT name, system_key, latitude, longitude FROM sites "
                 "WHERE latitude IS NOT NULL AND longitude IS NOT NULL ORDER BY latitude DESC")


def losses(start: date, end: date, key: str = "") -> pd.DataFrame:
    """Every finished day, with each number used to work out the lost energy."""
    return query("""
        SELECT l.name, l.system_key, l.day, d.kwp, d.sunlight_kwh_m2 AS sunlight,
               r.normal_ratio, l.energy_kwh AS actual, l.expected_kwh AS expected,
               l.lost_kwh AS lost, 100 * l.energy_kwh / nullif(l.expected_kwh, 0) AS percent
        FROM site_losses l JOIN site_daily d USING (source, system_key, day)
        JOIN site_reference r USING (source, system_key)
        WHERE l.day BETWEEN :start AND :end AND (:key = '' OR l.system_key = :key)
        ORDER BY l.day, l.name""", start=start, end=end, key=key)


def inverter_power(day: date, key: str) -> pd.DataFrame:
    """Power of each inverter every 15 minutes, as a % of the size of its panels."""
    return query("""
        SELECT to_timestamp(floor(extract(epoch FROM m.timestamp_utc) / 900) * 900) AS time,
               d.name AS inverter, avg(m.value) / 10 / nullif(d.kwp, 0) AS percent
        FROM measurements m JOIN sites s USING (source, system_key)
        JOIN devices d USING (source, system_key, device_id)
        WHERE m.abbreviation = 'P_AC' AND m.resolution = 'interval' AND m.system_key = :key
          AND m.timestamp_utc >= CAST(:day AS timestamp) AT TIME ZONE s.timezone
          AND m.timestamp_utc < (CAST(:day AS timestamp) + interval '1 day') AT TIME ZONE s.timezone
        GROUP BY 1, d.name, d.kwp ORDER BY d.name, 1""", day=str(day), key=key)


def site_history(key: str, days: int) -> pd.DataFrame:
    """The daily ratios behind 'normal output', the dust trend and the sensor check."""
    return query("""
        SELECT day, output_ratio, sunlight_kwh_m2 AS satellite, sensor_kwh_m2 AS sensor,
               sensor_ratio, completeness_pct AS received,
               coalesce(availability, 100) >= 99 AS all_on
        FROM site_daily WHERE system_key = :key AND day >= current_date - CAST(:days AS int)
        ORDER BY day""", key=key, days=days)


def month_by_site(month: date) -> pd.DataFrame:
    """Energy of each site in one month, and in the same month a year earlier."""
    return query("""
        SELECT name, sum(energy_kwh) FILTER (WHERE day >= CAST(:month AS date)) AS latest,
               sum(energy_kwh) FILTER (WHERE day < CAST(:month AS date)) AS before
        FROM site_daily
        WHERE date_trunc('month', day::timestamp)
              IN (CAST(:month AS timestamp), CAST(:month AS timestamp) - interval '1 year')
        GROUP BY 1 ORDER BY latest DESC NULLS LAST""", month=str(month))


def sub_period(period: Period, first: pd.Timestamp, time_format: str) -> Period:
    """The day, month or year behind one bar of energy_history, kept inside the period."""
    if time_format == "%d %b":
        return Period(f"{first:%d %b %Y}", first.date(), first.date())
    length = pd.DateOffset(months=1) if time_format == "%b %Y" else pd.DateOffset(years=1)
    last = (first + length - pd.Timedelta(days=1)).date()
    return Period(f"{first:{time_format}}", max(first.date(), period.start),
                  min(last, period.end))
