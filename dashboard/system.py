"""System page: one site in detail."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from common import (BLUE, ORANGE, REFRESH_SECONDS, STATUS_ICONS, TIMEZONE, age, bars,
                    collector_warning, energy, line, number, query, show)

HISTORY = {  # label: (grouping, date format, days back)
    "Days": ("day", "%d %b", 31),
    "Months": ("month", "%b %y", 730),
    "Years": ("year", "%Y", 36500),
}


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    sites = query("SELECT * FROM site_now ORDER BY kwp DESC")
    collector_warning(sites)
    left, right = st.columns([3, 1])
    name = left.selectbox("Site", sites["name"])
    site = sites[sites["name"] == name].iloc[0]
    key = site["system_key"]
    day = right.date_input("Day", datetime.now(ZoneInfo(TIMEZONE)).date())

    top = st.columns(6)
    top[0].metric("Status", STATUS_ICONS[site["status"]],
                  help=f"Last data {age(site['data_age_minutes'])} ago")
    top[1].metric("Power now", number(site["power_kw"], "kW"))
    top[2].metric("Today", energy(site["today_kwh"]))
    top[3].metric("This month", energy(site["month_kwh"]))
    top[4].metric("This year", energy(site["year_kwh"]))
    top[5].metric("Lifetime", energy(site["lifetime_kwh"]))

    alerts = query("SELECT kind, device, message FROM alerts WHERE system_key = :key", key=key)
    for alert in alerts.itertuples():
        st.warning(f"**{alert.kind}**{f' ({alert.device})' if alert.device else ''}: "
                   f"{alert.message}", icon="⚠️")

    day_filter = """m.system_key = :key AND m.resolution = 'interval'
        AND m.timestamp_utc >= CAST(:day AS timestamp) AT TIME ZONE s.timezone
        AND m.timestamp_utc < (CAST(:day AS timestamp) + interval '1 day') AT TIME ZONE s.timezone"""
    readings = query(f"""
        SELECT m.timestamp_utc AS time, m.abbreviation,
               CASE m.abbreviation WHEN 'E_Z_EVU' THEN m.value * 3600 / s.interval_seconds
                                   ELSE m.value END AS value
        FROM measurements m JOIN sites s USING (source, system_key)
        WHERE {day_filter} AND m.device_id = 'system' AND m.abbreviation IN ('E_Z_EVU', 'G_M0')
        ORDER BY 1""", key=key, day=str(day))
    st.subheader(f"Power and sunlight, {day:%d %B %Y}")
    if readings.empty:
        st.info("No detailed data for this day.")
    else:
        # With a time part, browsers read these as local time instead of UTC.
        whole_day = [f"{day}T00:00:00", f"{day + timedelta(days=1)}T00:00:00"]
        for abbreviation, title, color in (("E_Z_EVU", "Power (kW)", BLUE),
                                           ("G_M0", "Sunlight (W/m²)", ORANGE)):
            part = readings[readings["abbreviation"] == abbreviation]
            if len(part):
                show(line(part, "time", "value", title, color, area=True, height=180,
                          time_format="%H:%M", domain=whole_day))

    st.subheader("Energy")
    choice = st.segmented_control("Show", list(HISTORY), default="Days",
                                  label_visibility="collapsed") or "Days"
    group, time_format, days = HISTORY[choice]
    history = query("""
        SELECT date_trunc(:group, day::timestamp) AS period, sum(energy_kwh) AS kwh
        FROM site_daily WHERE system_key = :key AND day > current_date - CAST(:days AS int)
        GROUP BY 1 ORDER BY 1""", key=key, group=group, days=days)
    show(bars(history, "period", "kwh", "kWh", time_format, "kWh"))

    trend = query("""SELECT day, pr, availability FROM site_daily
                     WHERE system_key = :key AND day >= current_date - 91
                     ORDER BY day""", key=key)
    left, right = st.columns(2)
    with left:
        st.subheader("Performance ratio (PR)")
        st.caption("Output compared with what the sunlight allowed. Above 110% isn't possible "
                   "and points to a faulty sunlight sensor.")
        show(line(trend.dropna(subset="pr"), "day", "pr", "PR (%)", digits=1))
    with right:
        st.subheader("Availability")
        st.caption("How much of the time the system was able to produce.")
        if trend["availability"].notna().any():
            show(line(trend.dropna(subset="availability"), "day", "availability",
                      "Availability (%)", digits=1))
        else:
            st.info("VCOM has no availability figures for this site.")

    st.subheader("Inverters")
    inverters = query(f"""
        SELECT p.name, p.model, p.status, p.kwp, n.power_kw, p.daily_yield, p.pct_of_median,
               p.last_energy_day
        FROM inverter_performance p
        LEFT JOIN LATERAL (
            SELECT value / 1000 AS power_kw FROM measurements
            WHERE source = p.source AND system_key = p.system_key AND device_id = p.device_id
              AND abbreviation = 'P_AC' AND resolution = 'interval'
              AND timestamp_utc >= now() - interval '90 minutes'
            ORDER BY timestamp_utc DESC LIMIT 1) n ON true
        WHERE p.system_key = :key ORDER BY p.name""", key=key)
    st.dataframe(pd.DataFrame({
        "Inverter": inverters["name"], "Model": inverters["model"],
        "Status": inverters["status"].map(STATUS_ICONS).fillna("⚪ Unknown"),
        "Panels (kWp)": inverters["kwp"], "Power now (kW)": inverters["power_kw"],
        "kWh/kWp per day": inverters["daily_yield"],
        "% of typical": inverters["pct_of_median"],
        "Last energy": inverters["last_energy_day"],
    }), hide_index=True, width="stretch", column_config={
        "Panels (kWp)": st.column_config.NumberColumn(format="%.0f"),
        "Power now (kW)": st.column_config.NumberColumn(format="%.1f"),
        "kWh/kWp per day": st.column_config.NumberColumn(format="%.2f",
                                                         help="Average of the last 7 full days"),
        "% of typical": st.column_config.NumberColumn(
            format="%.0f%%", help="Compared with the site's middle inverter"),
        "Last energy": st.column_config.DateColumn(format="D MMM YYYY"),
    })


st.title("System")
page()
