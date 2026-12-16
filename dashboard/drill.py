"""Drill-downs: click from years to months, days, sites and inverters."""

from datetime import date

import pandas as pd
import streamlit as st

from data import (Period, energy_history, get_sites, inverter_days, inverter_power, losses,
                  number, power_curve, site_key, sub_period, sunlight_curve, today)
from ui import ORANGE, close_button, curve, download, energy_bars, lines, ranking, show, steps

NO_DETAIL = "The detailed data goes back about 90 days, so this day only has totals."


def energy_drill(name: str, period: Period, key: str, site: str, height: int = 300) -> None:
    """Energy over a period. Clicking a bar opens that year, month or day. For all sites
    together, a day can then be opened per site."""
    state = st.session_state.get(f"{name}-drill")
    if not state or state["start"] != (key, period.start, period.end):
        # Another site or period was chosen, so start at the top again.
        state = {"start": (key, period.start, period.end), "path": [], "site": ""}
        st.session_state[f"{name}-drill"] = state
    path = state["path"]
    current = path[-1] if path else period
    _path_buttons(name, state, f"{site}, {period.label.lower()}")

    if current.is_one_day:
        if key:
            day_report(key, site, current.start)
        else:
            _sites_on_day(name, state, current.start)
        return

    data, time_format = energy_history(current, key)
    if data.empty:
        st.info("No finished days in this period yet.")
        return

    def open_bar(picked: dict) -> None:
        path.append(sub_period(current, pd.Timestamp(picked["id"]), time_format))

    level = {"%d %b": "day", "%b %Y": "month", "%Y": "year"}[time_format]
    st.caption(f":material/touch_app: Click a bar to open that {level}. The gray marks show "
               "what's normal for the same sunlight.")
    show(energy_bars(data, time_format, height, pick=True), f"{name}-bars", open_bar)
    download(data.rename(columns={"time": "Date", "actual": "Actual kWh",
                                  "expected": "Expected kWh"}), f"{site} energy", f"{name}-file")


def _path_buttons(name: str, state: dict, top: str) -> None:
    """Where you are, as buttons that lead back up."""
    path = state["path"]
    if not path and not state["site"]:
        return

    def go_to(level: int) -> None:
        del path[level:]
        state["site"] = ""

    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        if path:
            st.button(top, key=f"{name}-top", icon=":material/arrow_back:", on_click=go_to,
                      args=[0])
        for level, step in enumerate(path, start=1):
            is_last = level == len(path) and not state["site"]
            st.button(step.label, key=f"{name}-level-{level}", disabled=is_last,
                      icon=":material/chevron_right:", on_click=go_to, args=[level])
        if state["site"]:
            if not path:  # the chosen period is itself one day
                st.button("All sites", key=f"{name}-top", icon=":material/arrow_back:",
                          on_click=go_to, args=[0])
            st.button(state["site"], key=f"{name}-level-site", disabled=True,
                      icon=":material/chevron_right:")


def _sites_on_day(name: str, state: dict, day: date) -> None:
    """All sites on one day. Clicking a site opens its day report."""
    if state["site"]:
        day_report(site_key(get_sites(), state["site"]), state["site"], day)
        return

    def open_site(picked: dict) -> None:
        state["site"] = picked["name"]

    left, right = st.columns(2)
    with left:
        st.markdown(f"#### Power, {day:%A %d %B}")
        power = power_curve(day, "")
        if power.empty:
            st.info(NO_DETAIL)
        else:
            show(curve(power, "kw", "kW", day=day, height=270))
    with right:
        finished = losses(day, day)
        if len(finished):
            st.markdown("#### Each site, compared with normal")
            chart = ranking(finished, "percent", "% of normal", 0, pick=True, line=100)
        else:
            st.markdown("#### Energy of each site so far")
            chart = ranking(get_sites(), "today_kwh", "kWh", 0, pick=True)
        st.caption(":material/touch_app: Click a site to open that day.")
        show(chart, f"{name}-sites", open_site)


def day_calculation(row: pd.Series) -> None:
    """Expected and lost energy of one site on one day, with the real numbers."""
    steps(("Site size", number(row["kwp"], "kWp")), "×",
          ("Sunlight that day", number(row["sunlight"], "kWh/m²", 2)), "×",
          ("Normal output", f"{100 * row['normal_ratio']:.1f}%"), "=",
          ("Expected energy", number(row["expected"], "kWh")))
    if row["lost"] > 0:
        steps(("Expected", number(row["expected"], "kWh")), "−",
              ("Actual", number(row["actual"], "kWh")), "=",
              ("Lost energy", number(row["lost"], "kWh")))
        st.caption(f"It made {row['percent']:.0f}% of the expected energy. That's below 90%, so "
                   "the difference counts as lost.")
    else:
        st.caption(f"It made {number(row['actual'], 'kWh')}, or {row['percent']:.0f}% of the "
                   "expected energy. Only days below 90% count as lost, so nothing was lost.")


def day_report(key: str, site: str, day: date) -> None:
    """Everything about one site on one day."""
    st.markdown(f"#### {site}, {day:%A %d %B %Y}")
    row = losses(day, day, key)
    if len(row):
        day_calculation(row.iloc[0])
    elif day == today():
        st.caption("Today isn't finished yet, so it can't be compared with normal.")
    power, inverters = power_curve(day, key), inverter_power(day, key)
    if power.empty:
        st.info(NO_DETAIL)
        return
    days = inverter_days(key)
    off = days.loc[(days["day"] == pd.Timestamp(day)) & (days["yield"] <= 0), "inverter"]
    if len(off):
        st.warning(f"**Made nothing that day:** {', '.join(off)}.", icon=":material/power_off:")
    left, right = st.columns(2)
    with left:
        st.markdown("**Power of the whole site**")
        show(curve(power, "kw", "kW", day=day, height=240))
    with right:
        st.markdown("**Each inverter**", help="Power as a percentage of the size of its panels, "
                    "so large and small inverters can be compared.")
        if inverters.empty:
            st.info("The inverters sent no data on this day.")
        else:
            show(lines(inverters, "percent", "inverter", "% of its size", 240, day=day))
    sunlight = sunlight_curve(day, key)
    if len(sunlight):
        st.markdown("**Sunlight on the panels**", help="Power should follow the same shape. If "
                    "sunlight is high and power is low, something is wrong.")
        show(curve(sunlight, "sunlight", "W/m²", ORANGE, 170, day=day))


def picked_day(name: str) -> None:
    """The day report opened by clicking a chart with the same name, with a close button."""
    picked = st.session_state.get(f"{name}-picked")
    if picked:
        with st.container(border=True, key=f"card-{name}-picked"):
            close_button(f"{name}-picked")
            day_report(*picked)


def open_day(name: str, key: str, site: str):
    """Returns what a chart should do when a day is clicked."""
    def opened(picked: dict) -> None:
        st.session_state[f"{name}-picked"] = (key, site, date.fromisoformat(picked["id"]))
    return opened
