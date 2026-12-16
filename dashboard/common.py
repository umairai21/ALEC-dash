"""Shared helpers: database queries, formatting and chart style.

The dashboard only reads from our own database, never from VCOM.
"""

import re

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy import text

from solar.config import get_settings
from solar.db.store import make_engine

TIMEZONE = "Asia/Dubai"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8a8a8a"
STATUS_ICONS = {"Online": "🟢 Online", "Delayed": "🟡 Delayed", "Offline": "🔴 Offline",
                "Unknown": "⚪ Unknown", "OK": "🟢 OK", "Low": "🟡 Low", "No data": "🔴 No data", "Back today": "🔵 Back today"}
REFRESH_SECONDS = 60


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
    if "name" in data:
        data["name"] = data["name"].map(short_name)
    if "site_name" in data:
        data["site_name"] = data["site_name"].map(short_name)
    return data


def short_name(name: str) -> str:
    """'ALEC DIC YARD 501 Kwp Solar Plant' becomes 'ALEC DIC YARD'."""
    name = re.sub(r"-?\s*\d+(\.\d+)?\s*kwp", "", name, flags=re.IGNORECASE)
    return re.sub(r"\s*solar plant\s*$", "", name, flags=re.IGNORECASE).strip()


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
        return "–"
    if minutes < 120:
        return f"{minutes:.0f} min"
    return f"{minutes / 60:.0f} h" if minutes < 2880 else f"{minutes / 1440:.0f} days"


def bars(data: pd.DataFrame, x: str, y: str, title: str, time_format: str, unit: str,
         bar_width: int = 14, digits: int = 0) -> alt.Chart:
    """Bars over time. Dates are shown as categories so every bar gets a clear place."""
    data = data.assign(label=data[x].dt.strftime(time_format))
    return alt.Chart(data).mark_bar(color=BLUE, cornerRadiusEnd=4).encode(
        x=alt.X("label:N", sort=None, title=None,
                axis=alt.Axis(labelAngle=0, labelOverlap=True, ticks=False)),
        y=alt.Y(f"{y}:Q", title=title),
        tooltip=[alt.Tooltip("label:N", title="Date"),
                 alt.Tooltip(f"{y}:Q", title=unit, format=f",.{digits}f")],
    ).properties(height=260)


def ranking(data: pd.DataFrame, value: str, title: str, digits: int = 2) -> alt.LayerChart:
    """Horizontal bars, highest first, with the value written at the end."""
    base = alt.Chart(data).encode(
        y=alt.Y("name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260, ticks=False)),
        x=alt.X(f"{value}:Q", title=title),
        tooltip=["name:N", alt.Tooltip(f"{value}:Q", title=title, format=f",.{digits}f")])
    return (base.mark_bar(color=BLUE, cornerRadiusEnd=4, height=16)
            + base.mark_text(align="left", dx=5, color="#191919").encode(
                text=alt.Text(f"{value}:Q", format=f",.{digits}f"))
            ).properties(height=34 * len(data) + 40)


def line(data: pd.DataFrame, x: str, y: str, title: str, color: str = BLUE,
         height: int = 220, digits: int = 0, area: bool = False,
         time_format: str = "%d %b", domain: list[str] | None = None) -> alt.LayerChart:
    """One line over time, with a marker and tooltip that follow the mouse."""
    hover = alt.selection_point(nearest=True, on="pointerover", fields=[x], empty=False)
    base = alt.Chart(data).encode(
        x=alt.X(f"{x}:T", title=None, axis=alt.Axis(grid=False, format=time_format),
                scale=alt.Scale(domain=domain) if domain else alt.Undefined),
        y=alt.Y(f"{y}:Q", title=title, axis=alt.Axis(minExtent=40)))
    mark = base.mark_area(color=color, opacity=0.15, line={"color": color, "strokeWidth": 2}) \
        if area else base.mark_line(color=color, strokeWidth=2)
    points = base.mark_point(color=color, filled=True, size=70).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip(f"{x}:T", title="Time", format="%d %b %Y %H:%M"),
                 alt.Tooltip(f"{y}:Q", title=title, format=f",.{digits}f")]).add_params(hover)
    return (mark + points).properties(height=height)


def show(chart) -> None:
    st.altair_chart(chart, width="stretch")


def collector_warning(sites: pd.DataFrame) -> None:
    if sites.empty:
        st.info("No data yet. Run `solar backfill` first.")
        st.stop()
    if (sites["status"] == "Unknown").any():
        st.warning("The data collector isn't running, so live figures are out of date. "
                   "Start it with start-solar.bat.", icon="⚠️")
