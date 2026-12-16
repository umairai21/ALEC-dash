"""Site page: one site in detail."""

import pandas as pd
import streamlit as st

from advice import alert_cards
from data import (REFRESH_SECONDS, age, energy, energy_history, get_alerts, get_sites,
                  inverter_days, number, period_totals, power_curve, query, site_key,
                  sunlight_curve, weekly_output, year_comparison)
from ui import (INVERTER_STATUS, ORANGE, card, change, curve, download, energy_bars, header,
                inverter_map, output_line, period_dropdown, show, site_dropdown, status_badge,
                stop_without_data, table, year_bars)


def production(period, key: str, name: str) -> None:
    if period.is_one_day:
        power, sunlight = power_curve(period.start, key), sunlight_curve(period.start, key)
        if power.empty:
            st.info("No detailed data for this day. Detailed data goes back about 90 days.")
            return
        st.markdown(f"#### Power, {period.start:%A %d %B}")
        show(curve(power, "kw", "kW", day=period.start))
        if len(sunlight):
            st.markdown("#### Sunlight on the panels")
            st.caption("Power should follow the same shape as the sunlight. If sunlight is high "
                       "and power is low, something is wrong.")
            show(curve(sunlight, "sunlight", "W/m²", ORANGE, 200, day=period.start))
        return
    data, time_format = energy_history(period, key)
    if data.empty:
        st.info("No finished days in this period.")
        return
    st.markdown(f"#### Energy, {period.label.lower()}")
    st.caption("The gray marks show what this site normally makes with the same sunlight.")
    show(energy_bars(data, time_format))
    download(data.rename(columns={"time": "Date", "actual": "Actual kWh",
                                  "expected": "Expected kWh"}), f"{name} energy")


def inverters(key: str) -> None:
    st.caption("An inverter turns the panels' power into usable electricity. If one stops, its "
               "part of the site produces nothing.")
    data = query("""
        SELECT p.name AS inverter, p.model, p.status, p.kwp, n.power_kw, p.daily_yield,
               p.pct_of_median, p.last_energy_day
        FROM inverter_performance p
        LEFT JOIN LATERAL (
            SELECT value / 1000 AS power_kw FROM measurements
            WHERE source = p.source AND system_key = p.system_key AND device_id = p.device_id
              AND abbreviation = 'P_AC' AND resolution = 'interval'
              AND timestamp_utc >= now() - interval '90 minutes'
            ORDER BY timestamp_utc DESC LIMIT 1) n ON true
        WHERE p.system_key = :key ORDER BY p.name""", key=key)
    columns = {
        "Power now": st.column_config.NumberColumn(format="%.1f kW"),
        "Size": st.column_config.NumberColumn(format="%.0f kWp"),
        "Last produced": st.column_config.DateColumn(format="D MMM YYYY"),
    }
    view = pd.DataFrame({
        "Inverter": data["inverter"], "Status": data["status"].map(INVERTER_STATUS),
        "Power now": data["power_kw"], "Size": data["kwp"], "Model": data["model"].fillna("–"),
        "Last produced": data["last_energy_day"]})
    if len(data) > 1:
        view.insert(3, "Compared with the others", data["pct_of_median"].clip(0, 120))
        columns["Compared with the others"] = st.column_config.ProgressColumn(
            format="%.0f%%", min_value=0, max_value=120,
            help="100% = the same as this site's typical inverter, over the last 7 days")
    table(view, columns)
    days = inverter_days(key)
    if len(days):
        st.markdown("#### The last 90 days")
        st.caption("Each square is one day. Darker blue means more energy, and orange means the "
                   "inverter made nothing that day.")
        show(inverter_map(days, days["yield"].max()))


def health(key: str) -> None:
    data = query("""SELECT day AS time, pr, availability FROM site_daily
                    WHERE system_key = :key AND day >= current_date - 91 ORDER BY day""", key=key)
    data["time"] = pd.to_datetime(data["time"])
    left, right = st.columns(2)
    with left:
        st.markdown("#### Performance ratio (PR)")
        st.caption("How well the site turns sunlight into energy. Above 110% isn't possible: "
                   "then the sunlight sensor is wrong.")
        if data["pr"].notna().any():
            show(curve(data.dropna(subset="pr"), "pr", "PR (%)", height=240, time_format="%d %b",
                       digits=1))
    with right:
        st.markdown("#### Availability")
        st.caption("How much of the time the site was able to produce. It should stay close to "
                   "100%, so a drop means equipment was off.")
        if data["availability"].notna().any():
            show(curve(data.dropna(subset="availability"), "availability", "Availability (%)",
                       height=240, time_format="%d %b", digits=1))
        else:
            st.info("VCOM has no availability figures for this site.")
    weeks = weekly_output(key)
    if len(weeks):
        st.markdown("#### Output for the same sunlight")
        st.caption("Each week compared with what this site normally makes (100%). A slow fall can "
                   "mean dusty panels, and a sudden drop usually means equipment was off.")
        show(output_line(weeks, height=220))


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    sites = get_sites()
    stop_without_data(sites)
    left, middle, _ = st.columns([1.4, 1, 0.6])
    with left:
        name = site_dropdown(sites, "details", include_all=False)
    with middle:
        period = period_dropdown("details")
    key = site_key(sites, name)
    site = sites[sites["system_key"] == key].iloc[0]
    with st.container(horizontal=True, vertical_alignment="center"):
        status_badge(site["status"])
        st.markdown(f":gray[Last data {age(site['data_age_minutes'])} · "
                    f"Size {site['kwp']:,.0f} kWp]")

    totals = period_totals(period, sites, key)
    top = st.columns(4)
    top[0].metric("Power now", number(site["power_kw"], "kW"), border=True,
                  icon=":material/bolt:", height="stretch")
    top[1].metric(f"Energy, {period.label.lower()}", energy(totals.kwh), change(totals.change_pct),
                  border=True, icon=":material/solar_power:", height="stretch",
                  delta_description=period.before_label if totals.change_pct is not None else None)
    top[2].metric("Compared with normal",
                  "–" if totals.expected_pct is None else f"{totals.expected_pct:.0f}%",
                  border=True, icon=":material/speed:", height="stretch",
                  help="Actual energy against what this site normally makes with the same "
                       "sunlight. Around 100% is good. Only known for finished days, so choose "
                       "a longer period if it's empty.")
    top[3].metric("Money saved", number(totals.aed, "AED"), border=True,
                  icon=":material/payments:", height="stretch",
                  help="Empty until this site has a price per kWh (TARIFFS in the .env file).")

    alerts = get_alerts()
    alerts = alerts[alerts["system_key"] == key]
    labels = ["Production", "Inverters", "Health",
              f"Alerts ({len(alerts)})" if len(alerts) else "Alerts"]
    tabs = st.tabs(labels)
    with tabs[0], card("production"):
        production(period, key, name)
    with tabs[0], card("years"):
        st.markdown("#### Compared with the year before")
        show(year_bars(year_comparison(key), height=240))
    with tabs[1], card("inverters"):
        inverters(key)
    with tabs[2], card("health"):
        health(key)
    with tabs[3]:
        alert_cards(alerts, show_site=False)


header("Site details", "Choose a site and a time period")
page()
