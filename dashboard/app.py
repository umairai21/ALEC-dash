"""Dashboard start page. Run with: .venv\\Scripts\\streamlit run dashboard/app.py"""

import streamlit as st

st.set_page_config(page_title="ALEC Solar", page_icon="☀️", layout="wide")
# Slightly smaller headline numbers, so they fit next to each other.
st.html("<style>[data-testid='stMetricValue'] {font-size: 1.6rem;}</style>")
st.navigation([
    st.Page("portfolio.py", title="Portfolio", icon="🏠", default=True),
    st.Page("system.py", title="System", icon="🔆"),
    st.Page("alerts.py", title="Alerts", icon="🚨"),
    st.Page("analysis.py", title="Analysis", icon="📊"),
]).run()
