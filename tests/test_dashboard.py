"""Opens every dashboard page with the real database and checks for errors."""

import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from streamlit.testing.v1 import AppTest

from solar.config import ConfigError, get_settings
from solar.db.store import make_engine

DASHBOARD = Path(__file__).parent.parent / "dashboard"


@pytest.fixture(autouse=True)
def loaded_database(monkeypatch):
    try:
        with make_engine(get_settings().database_url).connect() as conn:
            if not conn.execute(text("SELECT count(*) FROM site_daily")).scalar_one():
                pytest.skip("no data loaded yet")
    except (ConfigError, SQLAlchemyError):
        pytest.skip("local database not available")
    monkeypatch.setattr(sys, "path", [str(DASHBOARD), *sys.path])


def open_page(name):
    app = AppTest.from_file(str(DASHBOARD / name), default_timeout=60).run()
    assert not app.exception, app.exception
    return app


def choose(app, label, option):
    next(box for box in app.selectbox if box.label == label).set_value(option).run()
    assert not app.exception, f"{option}: {app.exception}"


def options(app, label):
    return next(box for box in app.selectbox if box.label == label).options


def test_overview_for_every_period():
    app = open_page("overview.py")
    for period in options(app, "Time period"):
        choose(app, "Time period", period)


def test_site_details_for_every_site_and_period():
    app = open_page("site_details.py")
    for site in options(app, "Site"):
        choose(app, "Site", site)
    for period in options(app, "Time period"):
        choose(app, "Time period", period)


def test_alerts_for_every_filter():
    app = open_page("alerts.py")
    for site in options(app, "Site"):
        choose(app, "Site", site)
    for level in options(app, "Show"):
        choose(app, "Show", level)


def test_alerts_always_start_with_all_sites():
    app = AppTest.from_file(str(DASHBOARD / "alerts.py"), default_timeout=60)
    app.session_state["site"] = "ALEC LINQ Factory"  # opened earlier on another page
    app.run()
    assert next(box for box in app.selectbox if box.label == "Site").value == "All sites"


def test_insights_shows_every_answer_for_every_period():
    app = open_page("insights.py")
    assert [box.label for box in app.selectbox] == ["Time period"]  # no question dropdown
    assert len(app.subheader) == 4
    for period in options(app, "Time period"):
        choose(app, "Time period", period)


def test_chart_data_matches_the_daily_totals():
    from data import inverter_days, query, weekly_output, year_comparison
    years = year_comparison("")
    assert len(years) == 12
    month = years.iloc[-1]
    for column, start in (("latest", month["time"]),
                          ("before", month["time"] - pd.DateOffset(years=1))):
        total = query("SELECT sum(energy_kwh) AS kwh FROM site_daily "
                      "WHERE date_trunc('month', day::timestamp) = :start",
                      start=start.to_pydatetime())["kwh"].iloc[0]
        assert month[column] == pytest.approx(total)
    days = inverter_days("")
    assert not days.duplicated(["name", "inverter", "day"]).any()
    assert days["day"].max() < pd.Timestamp(date.today())
    assert not weekly_output("").duplicated(["name", "time"]).any()


def test_drill_down_from_year_to_day():
    from data import Period, sub_period
    period = Period("All time", date(2000, 1, 1), date(2026, 12, 16))
    year = sub_period(period, pd.Timestamp("2026-01-01"), "%Y")
    assert (year.start, year.end) == (date(2026, 1, 1), date(2026, 12, 16))
    month = sub_period(year, pd.Timestamp("2026-11-01"), "%b %Y")
    assert (month.start, month.end) == (date(2026, 11, 1), date(2026, 11, 30))
    assert sub_period(month, pd.Timestamp("2026-11-12"), "%d %b").is_one_day


def test_opened_drill_downs_have_no_errors():
    from data import get_sites, make_period, sub_period
    site = get_sites().iloc[0]
    recent, old = date.today() - pd.Timedelta(days=5), date.today() - pd.Timedelta(days=300)
    for day in (recent, old):
        app = AppTest.from_file(str(DASHBOARD / "insights.py"), default_timeout=60)
        period = make_period("Last 90 days")
        for path_site in ("", site["name"]):  # all sites on that day, then one site
            app.session_state["lost-energy-drill"] = {
                "start": ("", period.start, period.end), "site": path_site,
                "path": [sub_period(period, pd.Timestamp(day), "%d %b")]}
            app.session_state["inverters-picked"] = (site["system_key"], site["name"], day)
            app.session_state["dust-week"] = (site["name"], str(day))
            app.run()
            assert not app.exception, app.exception


def test_explanations_give_the_same_results_as_the_database():
    from data import losses, query, site_history
    from explain import trend_line
    end = date.today() - pd.Timedelta(days=1)
    days = losses(end - pd.Timedelta(days=89), end)
    expected = days["kwp"] * days["sunlight"] * days["normal_ratio"]
    assert list(expected) == pytest.approx(list(days["expected"]))
    for trend in query("SELECT * FROM site_trends").itertuples():
        history = site_history(trend.system_key, 60).dropna(subset="output_ratio")
        _, slope, average = trend_line(history[history["all_on"]], "output_ratio")
        assert 100 * 30 * slope / average == pytest.approx(trend.output_pct_per_month)


def test_every_alert_has_advice_and_evidence():
    from advice import ADVICE
    migration = DASHBOARD.parent / "migrations" / "versions" / "0002_analytics.py"
    kinds = re.findall(r"SELECT '(?:critical|warning)'(?: AS severity)?, '([^']+)'",
                       migration.read_text(encoding="utf-8"))
    assert len(kinds) == 9
    assert set(kinds) == set(ADVICE)


def test_evidence_for_every_kind_of_alert():
    def page():
        from advice import ADVICE, evidence
        from data import get_sites
        import streamlit as st
        for number, kind in enumerate(ADVICE):
            with st.container(key=f"kind-{number}"):
                evidence(kind, get_sites()["system_key"].iloc[0])
    app = AppTest.from_function(page, default_timeout=60).run()
    assert not app.exception, app.exception


@pytest.mark.parametrize("raw, label", [
    ("ALEC DIC YARD 501 Kwp Solar Plant", "ALEC DIC Yard"),
    ("DUBAI SCIENCE PARK- 576.64kWp SOLAR CARPARK", "Dubai Science Park Solar Carpark"),
    ("ALEC LABOUR CAMP12", "ALEC Labour Camp 12"), ("AJI RENTAL", "AJI Rental")])
def test_site_names_are_readable(raw, label):
    from data import site_label
    assert site_label(raw) == label


def test_periods_compare_like_with_like(monkeypatch):
    import data
    monkeypatch.setattr(data, "today", lambda: date(2026, 12, 16))
    month = data.make_period("This month")
    assert (month.before_start, month.before_end) == (date(2026, 11, 1), date(2026, 11, 15))
    week = data.make_period("Last 7 days")
    assert (week.start, week.end) == (date(2026, 12, 9), date(2026, 12, 15))
    assert (week.before_start, week.before_end) == (date(2026, 12, 2), date(2026, 12, 8))
    year = data.make_period("This year")
    assert (year.before_start, year.before_end) == (date(2025, 1, 1), date(2025, 12, 15))
