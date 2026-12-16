"""Opens every dashboard page with the real database and checks for errors."""

import sys
from pathlib import Path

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


@pytest.mark.parametrize("name", ["portfolio.py", "alerts.py"])
def test_page_opens(name):
    open_page(name)


def test_system_page_for_every_site():
    app = open_page("system.py")
    for site in app.selectbox[0].options:
        app.selectbox[0].set_value(site).run()
        assert not app.exception, f"{site}: {app.exception}"
    for choice in ("Months", "Years"):
        app.button_group[0].set_value(choice).run()
        assert not app.exception, f"{choice}: {app.exception}"


def test_analysis_page_for_every_period():
    app = open_page("analysis.py")
    for period in ("7 days", "90 days", "12 months"):
        app.button_group[0].set_value(period).run()
        assert not app.exception, f"{period}: {app.exception}"
