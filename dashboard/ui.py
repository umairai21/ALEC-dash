"""Building blocks for the pages: dropdowns, cards and charts."""

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from data import ALL_SITES, PERIODS, Period, make_period, today

BLUE, ORANGE, GRAY, INK = "#257de0", "#f47230", "#8a8a8a", "#191919"
SERIES = [BLUE, ORANGE, "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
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
.steps {display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 4px 0 8px;}
.steps div {background: #f5f7fa; border: 1px solid #e2e6ec; border-radius: 10px;
            padding: 8px 14px;}
.steps div.result {background: #eaf3fe; border-color: #b5d4f8;}
.steps small {display: block; color: #5b6472; font-size: 0.8rem;}
.steps b {font-size: 1.1rem; font-weight: 600;}
.steps span {font-size: 1.3rem; color: #5b6472;}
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


def download(data: pd.DataFrame, name: str, key: str | None = None) -> None:
    st.download_button("Download for Excel", data.to_csv(index=False).encode("utf-8-sig"),
                       f"{name}.csv", "text/csv", icon=":material/download:", key=key)


def steps(*parts) -> None:
    """A calculation in boxes. Each part is a sign, or a (label, value) pair; the last is
    the result."""
    html = []
    for index, part in enumerate(parts):
        if isinstance(part, str):
            html.append(f"<span>{part}</span>")
        else:
            style = ' class="result"' if index == len(parts) - 1 else ""
            html.append(f"<div{style}><small>{escape(part[0])}</small>"
                        f"<b>{escape(part[1])}</b></div>")
    st.html(f'<div class="steps">{"".join(html)}</div>')


def close_button(state_name: str) -> None:
    """Closes something that stays open as long as st.session_state[state_name] is set."""
    st.button("Close", key=f"{state_name}-close", icon=":material/close:",
              on_click=lambda: st.session_state.pop(state_name, None))


# --- Charts ------------------------------------------------------------------

def show(chart, key: str = "", on_pick=None) -> None:
    """Draw a chart. With 'on_pick', clicking it calls on_pick(values of the clicked item).
    The chart must then be made with pick=True."""
    chart = chart.properties(background="#ffffff")
    if on_pick is None:
        st.altair_chart(chart, width="stretch")
        return
    # A new key after each click forgets the selection, so the same bar can be clicked again.
    counter = f"{key}-clicks"
    widget = f"{key}-{st.session_state.setdefault(counter, 0)}"

    def clicked() -> None:
        picked = st.session_state[widget]["selection"].get("pick")
        if picked:
            st.session_state[counter] += 1
            on_pick(picked[0])

    st.altair_chart(chart, width="stretch", key=widget, on_select=clicked,
                    selection_mode="pick")


def click_area(base: alt.Chart, *fields: str) -> alt.Chart:
    """An invisible layer over the whole band of a bar, so that small bars are easy to click."""
    return base.mark_rect(opacity=0.001, color="#ffffff", cursor="pointer").add_params(
        alt.selection_point(name="pick", fields=list(fields)))


def click_nearest(points: alt.Chart) -> alt.Chart:
    """Makes the nearest point of a line clickable. The data needs a text column 'id'."""
    return points.add_params(alt.selection_point(name="pick", fields=["id"], nearest=True))


def curve(data: pd.DataFrame, value: str, title: str, color: str = BLUE, height: int = 260,
          time_format: str = "%H:%M", digits: int = 0, day=None,
          pick: bool = False) -> alt.LayerChart:
    """A line over time with a light fill. With 'day', the axis covers that whole day."""
    scale = alt.Undefined
    if day is not None:
        # With a time part, browsers read these as local time instead of UTC.
        scale = alt.Scale(domain=[f"{day}T05:00:00", f"{day}T20:00:00"], clamp=True)
        data = data[data["time"].between(f"{day} 05:00", f"{day} 20:00")]
    data = data.assign(id=data["time"].dt.strftime("%Y-%m-%d"))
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
    return (area + (click_nearest(points) if pick else points)).properties(height=height)


def energy_bars(data: pd.DataFrame, time_format: str, height: int = 300,
                pick: bool = False) -> alt.LayerChart:
    """Blue bars for actual energy and a gray mark for the expected energy."""
    large = data["actual"].max() >= 10_000
    unit, factor = ("MWh", 1000) if large else ("kWh", 1)
    digits = 1 if large else 0
    data = data.assign(label=data["time"].dt.strftime(time_format),
                       id=data["time"].dt.strftime("%Y-%m-%d"),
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
    if pick:
        chart += click_area(base, "id")
    return chart.properties(height=height)


def ranking(data: pd.DataFrame, value: str, title: str, digits: int = 2,
            pick: bool = False, label: str = "name", line: float | None = None,
            row_height: int = 38) -> alt.LayerChart:
    """Horizontal bars, highest first, with the value written at the end. 'line' adds a
    dashed line at that value."""
    data = data.sort_values(value, ascending=False)
    highest = max(float(data[value].max()), line or 0)
    base = alt.Chart(data).encode(
        y=alt.Y(f"{label}:N", sort=list(data[label]), title=None,
                axis=alt.Axis(labelLimit=200, ticks=False)),
        tooltip=[alt.Tooltip(f"{label}:N", title="Name"),
                 alt.Tooltip(f"{value}:Q", title=title, format=f",.{digits}f")])
    x = alt.X(f"{value}:Q", title=title, axis=alt.Axis(tickCount=5),
              scale=alt.Scale(domain=[0, highest * 1.18 or 1]))
    chart = (base.mark_bar(color=BLUE, cornerRadiusEnd=4, height=18).encode(x=x)
             + base.mark_text(align="left", dx=6, color=INK).encode(
                 x=x, text=alt.Text(f"{value}:Q", format=f",.{digits}f")))
    if line is not None:
        chart += alt.Chart(pd.DataFrame({"x": [line]})).mark_rule(
            color=INK, strokeDash=[4, 4]).encode(x="x:Q")
    if pick:
        chart += click_area(base, label)
    return chart.properties(height=row_height * len(data) + 40)


def year_bars(data: pd.DataFrame, height: int = 280, pick: bool = False) -> alt.LayerChart:
    """Two bars per month: the last 12 months and the year before."""
    names = {"before": "Year before", "latest": "Last 12 months"}
    data = data.assign(label=data["time"].dt.strftime("%b %Y"),
                       id=data["time"].dt.strftime("%Y-%m-%d"))
    bars = data.melt("label", list(names), "period", "kwh").dropna()
    bars = bars.assign(period=bars["period"].map(names), mwh=bars["kwh"] / 1000)
    order = list(names.values())
    x = alt.X("label:N", sort=list(data["label"]), title=None,
              scale=alt.Scale(paddingInner=0.25),
              axis=alt.Axis(labelAngle=0, labelOverlap=True, ticks=False))
    chart = alt.layer(alt.Chart(bars).mark_bar(cornerRadiusEnd=3).encode(
        x=x,
        xOffset=alt.XOffset("period:N", sort=order, scale=alt.Scale(paddingInner=0.1)),
        y=alt.Y("mwh:Q", title="MWh", axis=alt.Axis(minExtent=44, tickCount=5)),
        color=alt.Color("period:N", sort=order, legend=alt.Legend(orient="top", title=None),
                        scale=alt.Scale(domain=order, range=["#b9c0ca", BLUE])),
        tooltip=[alt.Tooltip("label:N", title="Month"), alt.Tooltip("period:N", title="Bar"),
                 alt.Tooltip("mwh:Q", title="MWh", format=",.1f")]))
    if pick:
        months = data.assign(latest=data["latest"] / 1000, before=data["before"] / 1000)
        chart += click_area(alt.Chart(months).encode(x=x, tooltip=[
            alt.Tooltip("label:N", title="Month"),
            alt.Tooltip("latest:Q", title="MWh", format=",.1f"),
            alt.Tooltip("before:Q", title="MWh, year before", format=",.1f")]), "id")
    return chart.properties(height=height)


def inverter_map(data: pd.DataFrame, highest: float, pick: bool = False) -> alt.LayerChart:
    """A row per inverter and a square per day. Days without energy are orange."""
    data = data.assign(label=data["day"].dt.strftime("%d %b"),
                       id=data["day"].dt.strftime("%Y-%m-%d"))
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
    chart = worked + stopped
    if pick:
        chart += click_area(base, "id", "inverter")
    return chart.properties(height=26 * data["inverter"].nunique() + 30)


def output_line(data: pd.DataFrame, height: int = 170, pick: bool = False) -> alt.LayerChart:
    """Weekly output for the same sunlight, with a gray line at 100% (normal)."""
    data = data.assign(id=data["time"].dt.strftime("%Y-%m-%d"))
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["time"], empty=False)
    base = alt.Chart(data).encode(
        x=alt.X("time:T", title=None, axis=alt.Axis(grid=False, format="%b %y", tickCount=5)),
        y=alt.Y("output:Q", title="% of normal", scale=alt.Scale(domain=[0, 150]),
                axis=alt.Axis(values=[0, 50, 100, 150], minExtent=30)))
    points = base.mark_point(filled=True, size=80, color=BLUE).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("time:T", title="Week from", format="%d %b %Y"),
                 alt.Tooltip("output:Q", title="% of normal", format=".0f")]).add_params(hover)
    if pick:
        points = click_nearest(points)
    normal = alt.Chart(pd.DataFrame({"y": [100]})).mark_rule(
        color=GRAY, strokeDash=[4, 4]).encode(y="y:Q")
    return (normal + base.mark_line(color=BLUE, strokeWidth=2) + points).properties(height=height)


def lines(data: pd.DataFrame, value: str, group: str, title: str, height: int = 260,
          time_format: str = "%H:%M", digits: int = 0, day=None) -> alt.LayerChart:
    """One line per group, such as per inverter."""
    names = list(data[group].drop_duplicates())
    scale = alt.Undefined
    if day is not None:
        scale = alt.Scale(domain=[f"{day}T05:00:00", f"{day}T20:00:00"], clamp=True)
        data = data[data["time"].between(f"{day} 05:00", f"{day} 20:00")]
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["time", group],
                                empty=False)
    base = alt.Chart(data).encode(
        x=alt.X("time:T", title=None, scale=scale,
                axis=alt.Axis(grid=False, format=time_format, tickCount=6)),
        y=alt.Y(f"{value}:Q", title=title, axis=alt.Axis(minExtent=30, tickCount=5)),
        color=alt.Color(f"{group}:N",
                        scale=alt.Scale(domain=names, range=SERIES[:len(names)]),
                        legend=alt.Legend(orient="top", title=None, columns=3, labelLimit=140)))
    points = base.mark_point(filled=True, size=80).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip(f"{group}:N", title="Line"),
                 alt.Tooltip("time:T", title="Time", format="%H:%M" if day else "%d %b %Y"),
                 alt.Tooltip(f"{value}:Q", title=title, format=f".{digits}f")]).add_params(hover)
    return (base.mark_line(strokeWidth=2) + points).properties(height=height)


def spread(values: pd.Series, middle: float, title: str) -> alt.LayerChart:
    """How often each value occurs, with a dashed line at the middle value."""
    bars = alt.Chart(pd.DataFrame({"value": values})).mark_bar(color=BLUE, opacity=0.8).encode(
        x=alt.X("value:Q", bin=alt.Bin(maxbins=40), title=title),
        y=alt.Y("count():Q", title="Days", axis=alt.Axis(tickCount=4)),
        tooltip=[alt.Tooltip("value:Q", bin=alt.Bin(maxbins=40), title=title),
                 alt.Tooltip("count():Q", title="Days")])
    line = alt.Chart(pd.DataFrame({"x": [middle]})).encode(x="x:Q")
    return (bars + line.mark_rule(color=INK, strokeDash=[4, 4], strokeWidth=2)
            + line.mark_text(align="right", dx=-8, color=INK, fontWeight=600).encode(
                y=alt.value(8), text=alt.value(f"Middle: {middle:.1f}%"))).properties(height=200)


def dots(data: pd.DataFrame, value: str, title: str, groups: dict[str, str],
         line: float | None = None, trend: pd.DataFrame | None = None,
         height: int = 220) -> alt.LayerChart:
    """One dot per day, colored by the column 'group'. 'line' is a dashed level and 'trend'
    the two ends of a straight line."""
    chart = alt.layer(alt.Chart(data).mark_point(filled=True, size=55, opacity=0.85).encode(
        x=alt.X("day:T", title=None, axis=alt.Axis(grid=False, format="%d %b", tickCount=8)),
        y=alt.Y(f"{value}:Q", title=title, scale=alt.Scale(zero=False),
                axis=alt.Axis(tickCount=5)),
        color=alt.Color("group:N", scale=alt.Scale(domain=list(groups),
                                                  range=list(groups.values())),
                        legend=alt.Legend(orient="top", title=None, labelLimit=300)),
        tooltip=[alt.Tooltip("day:T", title="Day", format="%d %b %Y"),
                 alt.Tooltip(f"{value}:Q", title=title, format=".0f")]))
    if line is not None:
        chart += alt.Chart(pd.DataFrame({"y": [line]})).mark_rule(
            color=INK, strokeDash=[4, 4]).encode(y="y:Q")
    if trend is not None:
        chart += alt.Chart(trend).mark_line(color=INK, strokeWidth=2).encode(
            x="day:T", y=f"{value}:Q")
    return chart.properties(height=height)
