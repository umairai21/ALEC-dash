"""Dashboard start page. Run with: .venv\\Scripts\\streamlit run dashboard/app.py"""

import streamlit as st

from ui import STYLE

st.set_page_config(page_title="ALEC Solar", page_icon="☀️", layout="wide")
st.html(STYLE)
st.navigation([
    st.Page("overview.py", title="Overview", icon=":material/dashboard:", default=True),
    st.Page("site_details.py", title="Site details", icon=":material/solar_power:"),
    st.Page("alerts.py", title="Alerts", icon=":material/notifications:"),
    st.Page("insights.py", title="Insights", icon=":material/lightbulb:"),
], position="top").run()
