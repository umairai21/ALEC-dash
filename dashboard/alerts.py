"""Alerts page: what needs attention, and what to do about it."""

import streamlit as st

from advice import alert_cards
from data import ALL_SITES, REFRESH_SECONDS, get_alerts, get_sites
from ui import header, site_dropdown, stop_without_data

LEVELS = {"All alerts": None, "Urgent only": "critical", "To check only": "warning"}


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    sites, alerts = get_sites(), get_alerts()
    stop_without_data(sites)
    left, middle, _ = st.columns([1.4, 1, 0.6])
    with left:
        site = site_dropdown(sites, "alerts")
    with middle:
        level = LEVELS[st.selectbox("Show", list(LEVELS), key="alerts-level")]
    if site != ALL_SITES:
        alerts = alerts[alerts["site_name"] == site]
    if level:
        alerts = alerts[alerts["severity"] == level]
    alert_cards(alerts)
    st.caption("VCOM's own alarms aren't shown, because this VCOM account can't read them. These "
               "alerts are worked out from the data, and disappear once a problem is solved.")


header("Alerts", "What needs your attention, and what to do about it")
page()
