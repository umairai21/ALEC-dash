"""Building blocks for the pages: dropdowns, cards and charts."""

import altair as alt
import pandas as pd
import streamlit as st

from data import ALL_SITES, PERIODS, Period, make_period, today

BLUE, ORANGE, GRAY, INK = "#257de0", "#f47230", "#8a8a8a", "#191919"
STATUS = {  # status: (text, color, icon)
    "Online": ("Online", "green", ":material/check_circle:"),
    "Delayed": ("Data delayed", "orange", ":material/schedule:"),
    "Offline": ("Offline", "red", ":material/error:"),
    "Unknown": ("Not updating", "gray", ":material/help:"),
}
INVERTER_STATUS = {"OK": "🟢 Working", "Low": "🟡 Weak", "No data": "🔴 Not reporting",
                   "Back today": "🔵 Back today", "Unknown": "⚪ Unknown"}

STYLE = """<style>
[data-testid="stMainBlockContainer"] {max-width: 1280px; padding-top: 4.5rem;}
[class*="st-key-card"], [data-testid="stMetric"] {
    background: #ffffff; border-radius: 14px; box-shadow: 0 1px 3px rgba(16, 24, 40, 0.07);}
[data-testid="stMetricLabel"] p {color: #5b6472;}
[data-testid="stProgressBarTrack"] {background: #e6ebf2;}
</style>"""


# --- Page parts --------------------------------------------------------------

def header(title: str, subtitle: str) -> None:
    st.title(title, anchor=False)
    st.markdown(f":gray[{subtitle}]")


def card(name: str, **options):
    """A white box. The name must be unique on the page."""
    return st.container(border=True, key=f"card-{name}", **options)


def status_badge(status: str) -> None:
    label, color, icon = STATUS[status]
    st.badge(label, color=color, icon=icon)


def stop_without_data(sites: pd.DataFrame) -> None:
    if sites.empty:
        st.info("There's no data yet. Run `solar backfill` first.", icon=":material/info:")
        st.stop()
    if (sites["status"] == "Unknown").any():
        st.warning("**These numbers aren't updating.** The data collector isn't running. "
                   "Double-click start-solar.bat to start it.", icon=":material/sync_problem:")


def site_dropdown(sites: pd.DataFrame, page: str, include_all: bool = True) -> str:
    """Pages with 'All sites' always start there, so that no problem stays hidden.
    The site details page remembers the last site, or the one opened from a card."""
    if include_all:
        return st.selectbox("Site", [ALL_SITES, *sites["name"]], key=f"{page}-site")
    options, key = list(sites["name"]), f"{page}-site"
    if st.session_state.get(key) not in options:
        remembered = st.session_state.get("site")
        st.session_state[key] = remembered if remembered in options else options[0]
    st.session_state["site"] = st.selectbox("Site", options, key=key)
    return st.session_state["site"]


def period_dropdown(page: str, default: str = "Today", options: list[str] = PERIODS) -> Period:
    label = st.selectbox("Time period", options, index=options.index(default),
                         key=f"{page}-period")
    if label != "Choose dates":
        return make_period(label)
    month_ago = today() - pd.Timedelta(days=30)
    dates = st.date_input("From and to", (month_ago, today() - pd.Timedelta(days=1)),
                          max_value=today(), format="DD/MM/YYYY", key=f"{page}-dates")
    return make_period(label, dates if isinstance(dates, tuple) else (dates,))


def change(percent: float | None) -> str | None:
    """Text for the small arrow under a number."""
    return None if percent is None else f"{percent:+.0f}%"


def table(data: pd.DataFrame, columns: dict | None = None) -> None:
    st.dataframe(data, hide_index=True, width="stretch", column_config=columns or {})


def download(data: pd.DataFrame, name: str) -> None:
    st.download_button("Download for Excel", data.to_csv(index=False).encode("utf-8-sig"),
                       f"{name}.csv", "text/csv", icon=":material/download:")


# --- Charts ------------------------------------------------------------------

def show(chart) -> None:
    st.altair_chart(chart.properties(background="#ffffff"), width="stretch")


def curve(data: pd.DataFrame, value: str, title: str, color: str = BLUE, height: int = 260,
          time_format: str = "%H:%M", digits: int = 0, day=None) -> alt.LayerChart:
    """A line over time with a light fill. With 'day', the axis covers that whole day."""
    scale = alt.Undefined
    if day is not None:
        # With a time part, browsers read these as local time instead of UTC.
        scale = alt.Scale(domain=[f"{day}T05:00:00", f"{day}T20:00:00"], clamp=True)
        data = data[data["time"].between(f"{day} 05:00", f"{day} 20:00")]
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["time"], empty=False)
    base = alt.Chart(data).encode(
        x=alt.X("time:T", title=None, scale=scale,
                axis=alt.Axis(grid=False, format=time_format, tickCount=8)),
        y=alt.Y(f"{value}:Q", title=title, axis=alt.Axis(minExtent=44, tickCount=5)))
    area = base.mark_area(opacity=0.14, color=color,
                          line={"color": color, "strokeWidth": 2.5})
    points = base.mark_point(filled=True, size=90, color=color).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("time:T", title="Time", format="%d %b %Y, %H:%M" if day else "%d %b %Y"),
                 alt.Tooltip(f"{value}:Q", title=title, format=f",.{digits}f")]).add_params(hover)
    return (area + points).properties(height=height)


def energy_bars(data: pd.DataFrame, time_format: str, height: int = 300) -> alt.LayerChart:
    """Blue bars for actual energy and a gray mark for the expected energy."""
    large = data["actual"].max() >= 10_000
    unit, factor = ("MWh", 1000) if large else ("kWh", 1)
    digits = 1 if large else 0
    data = data.assign(label=data["time"].dt.strftime(time_format),
                       actual=data["actual"] / factor, expected=data["expected"] / factor,
                       bar="Actual", mark="Expected")
    names = ["Actual", "Expected"] if data["expected"].notna().any() else ["Actual"]
    colors = alt.Scale(domain=names, range=[BLUE, GRAY][:len(names)])
    legend = alt.Legend(orient="top", title=None) if len(names) > 1 else None
    tooltip = [alt.Tooltip("label:N", title="Date"),
               alt.Tooltip("actual:Q", title=f"Actual ({unit})", format=f",.{digits}f")]
    if len(names) > 1:
        tooltip.append(alt.Tooltip("expected:Q", title=f"Expected ({unit})",
                                   format=f",.{digits}f"))
    base = alt.Chart(data).encode(
        x=alt.X("label:N", sort=None, title=None, scale=alt.Scale(paddingInner=0.3),
                axis=alt.Axis(labelAngle=0, labelOverlap=True, ticks=False)), tooltip=tooltip)
    chart = base.mark_bar(cornerRadiusEnd=4).encode(
        y=alt.Y("actual:Q", title=unit, axis=alt.Axis(minExtent=44, tickCount=5)),
        color=alt.Color("bar:N", scale=colors, legend=legend))
    if len(names) > 1:
        chart += base.transform_filter("isValid(datum.expected)").mark_tick(
            thickness=3, bandSize=24 if len(data) < 20 else 12).encode(
            y="expected:Q", color=alt.Color("mark:N", scale=colors, legend=legend))
    return chart.properties(height=height)


def ranking(data: pd.DataFrame, value: str, title: str, digits: int = 2) -> alt.LayerChart:
    """Horizontal bars, highest first, with the value written at the end."""
    base = alt.Chart(data).encode(
        y=alt.Y("name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=200, ticks=False)),
        x=alt.X(f"{value}:Q", title=title, axis=alt.Axis(tickCount=5),
                scale=alt.Scale(domain=[0, float(data[value].max()) * 1.12 or 1])),
        tooltip=[alt.Tooltip("name:N", title="Site"),
                 alt.Tooltip(f"{value}:Q", title=title, format=f",.{digits}f")])
    return (base.mark_bar(color=BLUE, cornerRadiusEnd=4, height=18)
            + base.mark_text(align="left", dx=6, color=INK).encode(
                text=alt.Text(f"{value}:Q", format=f",.{digits}f"))
            ).properties(height=38 * len(data) + 40)


def year_bars(data: pd.DataFrame, height: int = 280) -> alt.Chart:
    """Two bars per month: the last 12 months and the year before."""
    names = {"before": "Year before", "latest": "Last 12 months"}
    data = data.assign(label=data["time"].dt.strftime("%b %Y"))
    bars = data.melt("label", list(names), "period", "kwh").dropna()
    bars = bars.assign(period=bars["period"].map(names), mwh=bars["kwh"] / 1000)
    order = list(names.values())
    return alt.Chart(bars).mark_bar(cornerRadiusEnd=3).encode(
        x=alt.X("label:N", sort=list(data["label"]), title=None,
                scale=alt.Scale(paddingInner=0.25),
                axis=alt.Axis(labelAngle=0, labelOverlap=True, ticks=False)),
        xOffset=alt.XOffset("period:N", sort=order, scale=alt.Scale(paddingInner=0.1)),
        y=alt.Y("mwh:Q", title="MWh", axis=alt.Axis(minExtent=44, tickCount=5)),
        color=alt.Color("period:N", sort=order, legend=alt.Legend(orient="top", title=None),
                        scale=alt.Scale(domain=order, range=["#b9c0ca", BLUE])),
        tooltip=[alt.Tooltip("label:N", title="Month"), alt.Tooltip("period:N", title="Bar"),
                 alt.Tooltip("mwh:Q", title="MWh", format=",.1f")]).properties(height=height)


def inverter_map(data: pd.DataFrame, highest: float) -> alt.LayerChart:
    """A row per inverter and a square per day. Days without energy are orange."""
    data = data.assign(label=data["day"].dt.strftime("%d %b"))
    labels = list(data["label"].drop_duplicates())
    base = alt.Chart(data).encode(
        x=alt.X("label:N", sort=labels, title=None, scale=alt.Scale(padding=0),
                axis=alt.Axis(values=labels[::14], labelAngle=0, labelOverlap=True, ticks=False)),
        y=alt.Y("inverter:N", title=None, scale=alt.Scale(paddingInner=0.12),
                axis=alt.Axis(labelLimit=120, minExtent=120, ticks=False)),
        tooltip=[alt.Tooltip("inverter:N", title="Inverter"), alt.Tooltip("label:N", title="Day"),
                 alt.Tooltip("yield:Q", title="kWh per kWp", format=".2f")])
    worked = base.transform_filter("datum.yield > 0").mark_rect().encode(
        color=alt.Color("yield:Q", legend=None,
                        scale=alt.Scale(domain=[0, highest], range=["#e3eefb", "#0f4f9c"])))
    stopped = base.transform_filter("datum.yield <= 0").mark_rect(color=ORANGE)
    return (worked + stopped).properties(height=26 * data["inverter"].nunique() + 30)


def output_line(data: pd.DataFrame, height: int = 170) -> alt.LayerChart:
    """Weekly output for the same sunlight, with a gray line at 100% (normal)."""
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["time"], empty=False)
    base = alt.Chart(data).encode(
        x=alt.X("time:T", title=None, axis=alt.Axis(grid=False, format="%b %y", tickCount=5)),
        y=alt.Y("output:Q", title="% of normal", scale=alt.Scale(domain=[0, 150]),
                axis=alt.Axis(values=[0, 50, 100, 150], minExtent=30)))
    points = base.mark_point(filled=True, size=80, color=BLUE).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("time:T", title="Week from", format="%d %b %Y"),
                 alt.Tooltip("output:Q", title="% of normal", format=".0f")]).add_params(hover)
    normal = alt.Chart(pd.DataFrame({"y": [100]})).mark_rule(
        color=GRAY, strokeDash=[4, 4]).encode(y="y:Q")
    return (normal + base.mark_line(color=BLUE, strokeWidth=2) + points).properties(height=height)
