"""Portfolio page: all sites at a glance."""

import pandas as pd
import streamlit as st

from common import (REFRESH_SECONDS, STATUS_ICONS, age, bars, collector_warning, energy, number,
                    query, ranking, show)


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    sites = query("SELECT * FROM site_now ORDER BY kwp DESC")
    collector_warning(sites)
    alerts = query("SELECT severity FROM alerts")

    critical = int((alerts["severity"] == "critical").sum())
    warnings = len(alerts) - critical
    if critical:
        st.error(f"**{critical} critical** and {warnings} other alerts. See the Alerts page.",
                 icon="🚨")
    elif warnings:
        st.warning(f"{warnings} alerts, none critical. See the Alerts page.", icon="⚠️")
    else:
        st.success("No alerts.", icon="✅")

    top = st.columns(5)
    top[0].metric("Power now", number(sites["power_kw"].sum(min_count=1), "kW"))
    top[1].metric("Energy today", energy(sites["today_kwh"].sum()))
    top[2].metric("This month", energy(sites["month_kwh"].sum()))
    top[3].metric("This year", energy(sites["year_kwh"].sum()))
    top[4].metric("Lifetime", energy(sites["lifetime_kwh"].sum()))

    priced = sites[sites["tariff"].notna()]
    bottom = st.columns(5)
    bottom[0].metric("CO₂ avoided, lifetime", number(sites["lifetime_co2_kg"].sum() / 1000, "t"))
    bottom[1].metric("Saved this year",
                     number((priced["year_kwh"] * priced["tariff"]).sum(), "AED")
                     if len(priced) else "–",
                     help="Energy × tariff, only for sites with a known tariff.")
    if len(priced) < len(sites):
        st.caption(f"Savings cover {len(priced)} of {len(sites)} sites. The others have no tariff "
                   "in VCOM; add them with TARIFFS in the .env file.")

    st.subheader("Sites")
    table = pd.DataFrame({
        "Site": sites["name"],
        "Status": sites["status"].map(STATUS_ICONS),
        "Last data": sites["data_age_minutes"].map(age),
        "Size (kWp)": sites["kwp"],
        "Power (kW)": sites["power_kw"],
        "Today (kWh)": sites["today_kwh"],
        "Today (kWh/kWp)": sites["today_kwh"] / sites["kwp"],
        "Month (kWh)": sites["month_kwh"],
        "Year (kWh)": sites["year_kwh"],
    })
    st.dataframe(table, hide_index=True, width="stretch", column_config={
        "Size (kWp)": st.column_config.NumberColumn(format="%.0f"),
        "Power (kW)": st.column_config.NumberColumn(format="%.0f"),
        "Today (kWh)": st.column_config.NumberColumn(format="localized", step=1),
        "Today (kWh/kWp)": st.column_config.NumberColumn(format="%.2f"),
        "Month (kWh)": st.column_config.NumberColumn(format="localized", step=1),
        "Year (kWh)": st.column_config.NumberColumn(format="localized", step=1),
    })

    left, right = st.columns(2)
    with left:
        st.subheader("Energy per day, all sites")
        daily = query("""SELECT day, sum(energy_kwh) / 1000 AS mwh FROM site_daily
                         WHERE day >= current_date - 30
                         GROUP BY day ORDER BY day""")
        show(bars(daily, "day", "mwh", "MWh", "%d %b", "MWh", digits=2))
    with right:
        st.subheader("Yield ranking, last 30 days")
        st.caption("Average daily energy per kWp, so large and small sites can be compared.")
        show(ranking(query("""SELECT name, avg(specific_yield) AS yield FROM site_daily
                              WHERE day >= current_date - 30 GROUP BY name"""),
                     "yield", "kWh per kWp per day"))


st.title("Portfolio")
page()
