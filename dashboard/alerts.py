"""Alerts page: everything that needs attention now."""

import pandas as pd
import streamlit as st

from common import REFRESH_SECONDS, collector_warning, query


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    collector_warning(query("SELECT * FROM site_now"))
    alerts = query("SELECT * FROM alerts ORDER BY severity, site_name, kind, device")
    if alerts.empty:
        st.success("No alerts.", icon="✅")
    for severity, title in (("critical", "🔴 Critical"), ("warning", "🟡 Warning")):
        part = alerts[alerts["severity"] == severity]
        if len(part):
            st.subheader(f"{title} ({len(part)})")
            st.dataframe(pd.DataFrame({
                "Site": part["site_name"], "Alert": part["kind"],
                "Inverter": part["device"].fillna(""), "Details": part["message"],
            }), hide_index=True, width="stretch")

    with st.expander("What triggers an alert?"):
        st.markdown("""
- **No data:** nothing received for over 30 minutes in daylight.
- **Site or inverter at zero:** no output while sunlight is above 200 W/m².
- **Inverter not reporting:** it sent almost no readings yesterday while its site did. It may be
  switched off, or only disconnected from the data logger.
- **Weak inverter:** more than 10% below its site's typical inverter over 7 days.
- **Low output:** the site made less than 80% of its expected energy on its latest checked day.
- **Suspect sunlight sensor:** PR above 110%, or a large difference from satellite sunlight.
- **Missing readings:** less than 95% of yesterday's readings arrived.
- **Possible dust:** output for the same sunlight is falling by more than 5% a month.

VCOM's own alarms aren't included because this VCOM account has no access to them.
""")


st.title("Alerts")
page()
