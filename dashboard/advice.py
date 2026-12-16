"""Explains each kind of alert in plain words, with what to do about it."""

import pandas as pd
import streamlit as st

from ui import card

ADVICE = {  # kind of alert: (what it means, what to do)
    "No data": ("The site has stopped sending data. It may still be producing.",
                "Check the internet connection and power of the site's data logger."),
    "Site at zero": ("The sun is shining but the whole site produces nothing.",
                     "Treat as urgent. Check the main breaker and the grid connection."),
    "Inverter at zero": ("The sun is shining but this inverter produces nothing.",
                         "Check the inverter's display for an error, and its breakers."),
    "Inverter not reporting": ("This inverter sent almost no data yesterday while the site did. "
                               "It may be off, or only disconnected.",
                               "Ask someone on site whether it is running."),
    "Weak inverter": ("This inverter makes clearly less than the others at the same site.",
                      "Look for shade, dirt or a disconnected string of panels. If it was off "
                      "recently, see whether it recovers in a few days."),
    "Low output": ("The site made much less energy than it normally does with that sunlight.",
                   "Open the site and look at its inverters first."),
    "Suspect sunlight sensor": ("The sunlight sensor disagrees strongly with the satellite. The "
                                "panels are probably fine, but the site's PR can't be trusted.",
                                "Have the sensor cleaned, checked or replaced."),
    "Missing readings": ("Part of yesterday's data never arrived.",
                         "Nothing if it happens once. If it repeats, check the connection."),
    "Possible dust": ("The site makes less and less energy from the same sunlight.",
                      "Check whether the panels need cleaning."),
}


def alert_cards(alerts: pd.DataFrame, show_site: bool = True) -> None:
    if alerts.empty:
        st.success("**All good.** Nothing needs your attention here.",
                   icon=":material/check_circle:")
    for position, alert in enumerate(alerts.itertuples()):
        meaning, action = ADVICE.get(alert.kind, ("", ""))
        with card(f"alert-{position}"):
            with st.container(horizontal=True, vertical_alignment="center"):
                if alert.severity == "critical":
                    st.badge("Urgent", color="red", icon=":material/error:")
                else:
                    st.badge("To check", color="orange", icon=":material/warning:")
                place = [alert.site_name if show_site else None, alert.device]
                st.markdown(":gray[" + " · ".join(part for part in place
                                                  if isinstance(part, str)) + "]")
            st.markdown(f"#### {alert.kind}")
            st.markdown(f"{alert.message}.")
            left, right = st.columns(2)
            left.markdown(f":gray[What it means]  \n{meaning}")
            right.markdown(f":gray[What to do]  \n{action}")
