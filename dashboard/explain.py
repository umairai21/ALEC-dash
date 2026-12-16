"""Shows how each result was worked out, with the real numbers and the data behind it."""

from datetime import timedelta

import numpy as np
import pandas as pd
import streamlit as st

from data import Period, energy, losses, number, query, site_history, today
from drill import day_calculation
from ui import BLUE, ORANGE, dots, lines, ranking, show, spread, steps


def site_choice(name: str, sites: list[str], default: str) -> str:
    """Buttons to choose which site is used as the example."""
    return st.pills("Show the calculation for", sites, default=default,
                    key=f"{name}-{default}") or default


def lost_energy(key: str, period: Period) -> None:
    days = losses(period.start, period.end, key)
    if days.empty:
        st.info("No finished days in this period.")
        return
    ratios = 100 * site_history(key, 365)["output_ratio"].dropna()
    worst = days.loc[days["percent"].idxmin()]

    st.markdown("**Step 1. What does this site normally make?**")
    st.caption(f"For each of the last {len(ratios)} days, we divide the energy by the site's size "
               "and by the sunlight the satellite measured. The middle value is the 'normal "
               "output'. A few bad days hardly change a middle value.")
    show(spread(ratios, 100 * worst["normal_ratio"], "Output for the sunlight (%)"))

    st.markdown("**Step 2. What should it have made on a day?**")
    st.caption(f"As an example, the weakest day in this period: {worst['day']:%A %d %B %Y}.")
    day_calculation(worst)

    st.markdown("**Step 3. Add up the days that fell short**")
    counted = days["lost"] > 0
    groups = {"Counted as lost (below 90%)": ORANGE, "Normal day": BLUE}
    show(dots(days.assign(group=np.where(counted, *groups)), "percent", "% of expected",
              groups, line=90))
    steps(("Days checked", str(len(days))), "→", ("Days below 90%", str(int(counted.sum()))),
          "→", ("Lost in total", energy(days["lost"].sum())))
    st.caption("This is an estimate. Season, dust and weather also play a part.")


def inverters(key: str) -> None:
    data = query("SELECT *, name AS inverter FROM inverter_performance "
                 "WHERE system_key = :key ORDER BY name", key=key)
    known = data.dropna(subset="daily_yield")
    if known.empty:
        st.info("No inverter data in the last 7 finished days.")
        return
    st.markdown("**Step 1. Energy of each inverter, for its size**")
    st.caption("The average of the last 7 finished days, divided by the size of its panels.")
    if len(data) < 2:
        show(ranking(known, "daily_yield", "kWh per kWp per day", label="inverter"))
        st.caption("This site has one inverter, so there's nothing to compare it with. It only "
                   "gets an alert when it stops.")
        return
    middle = known["median_yield"].iloc[0]
    show(ranking(known, "daily_yield", "kWh per kWp per day", label="inverter",
                 line=0.9 * middle))
    st.caption("The dashed line is 90% of the middle inverter. Below it, an inverter is weak.")
    missing = data[data["daily_yield"].isna()]
    if len(missing):
        st.caption(f"Left out, because it sent too little data in those 7 days: "
                   f"{', '.join(missing['inverter'])}.")
    lowest = known.loc[known["daily_yield"].idxmin()]
    st.markdown("**Step 2. Compare the lowest with the middle one**")
    steps((lowest["inverter"], f"{lowest['daily_yield']:.2f}"), "÷",
          ("Middle inverter", f"{middle:.2f}"), "=",
          ("Compared with the others", f"{lowest['pct_of_median']:.0f}%"))


def trend_line(history: pd.DataFrame, value: str) -> tuple[pd.DataFrame, float, float]:
    """The best straight line through the days: its two ends, change per day, and average."""
    x = (history["day"] - history["day"].min()).dt.days
    slope, start = np.polyfit(x, history[value].astype(float), 1)
    ends = pd.DataFrame({"day": [history["day"].min(), history["day"].max()],
                         value: [start, start + slope * x.max()]})
    return ends, slope, history[value].mean()


def trend(key: str) -> None:
    """The change in output for the same sunlight, used as a sign of dust."""
    history = site_history(key, 60).dropna(subset="output_ratio")
    history["percent"] = 100 * history["output_ratio"]
    used = history[history["all_on"]]
    st.markdown("**Step 1. Output for the same sunlight, each day**")
    st.caption("Energy divided by the site's size and the satellite's sunlight. Days when part of "
               "the site was off are left out, because they would look like dust.")
    groups = {"Used": BLUE, "Left out (equipment was off)": "#b9c0ca"}
    enough = len(used) >= 20
    if enough:
        ends, slope, average = trend_line(used, "percent")
    show(dots(history.assign(group=np.where(history["all_on"], *groups)), "percent",
              "Output (%)", groups, trend=ends if enough else None))
    if not enough:
        st.info(f"Only {len(used)} normal days in the last 60. At least 20 are needed.")
        return
    st.markdown("**Step 2. Change per month, from the straight line**")
    steps(("Change per day", f"{slope:+.3f}"), "×", ("Days", "30"), "÷",
          ("Average output", f"{average:.1f}"), "=",
          ("Change per month", f"{100 * 30 * slope / average:+.1f}%"))
    st.caption("Below −5% a month, we call it possible dust. Panels work better in cool weather, "
               "so a rise towards winter is normal.")


def sensor(key: str) -> None:
    """The site's own sunlight sensor against the satellite."""
    both = site_history(key, 30).dropna(subset=["sensor", "satellite"])
    if both.empty:
        st.info("No sensor data in the last 30 days.")
        return
    st.markdown("**The site's sunlight sensor against the satellite**")
    names = {"satellite": "Satellite", "sensor": "Sensor at the site"}
    show(lines(both.rename(columns={"day": "time", **names}).melt(
        "time", list(names.values()), "source", "value"),
        "value", "source", "kWh/m² per day", 220, "%d %b", 2))
    last = both.iloc[-1]
    steps(("Sensor", number(last["sensor"], "kWh/m²", 2)), "÷",
          ("Satellite", number(last["satellite"], "kWh/m²", 2)), "=",
          (f"On {last['day']:%d %B}", f"{100 * last['sensor_ratio']:.0f}%"))
    st.caption(f"The average over these {len(both)} days is "
               f"{100 * both['sensor_ratio'].mean():.0f}%. If it's below 60% or above 140%, or "
               "the PR goes above 110%, we say the sensor is wrong.")


def readings(key: str) -> None:
    """How complete the data of each day is."""
    history = site_history(key, 30).dropna(subset="received")
    if history.empty:
        return
    least = history["received"].min()
    st.markdown("**Readings received**")
    st.caption("The readings we got, divided by the number a full day should have. The least "
               f"complete of these {len(history)} days has {least:.1f}%.")
    if least < 99:
        groups = {"Complete enough": BLUE, "Missing readings (below 95%)": ORANGE}
        show(dots(history.assign(group=np.where(history["received"] >= 95, *groups)), "received",
                  "% received", groups, line=95, height=160))


def recent_days(key: str) -> None:
    """The last 30 days against normal, as evidence for an alert."""
    end = today() - timedelta(days=1)
    data = losses(end - timedelta(days=29), end, key)
    if data.empty:
        st.info("No finished days to show.")
        return
    groups = {"Below 90% of normal": ORANGE, "Normal day": BLUE}
    show(dots(data.assign(group=np.where(data["lost"] > 0, *groups)), "percent", "% of normal",
              groups, line=90))
    st.markdown(f"**The calculation for {data['day'].iloc[-1]:%A %d %B}**")
    day_calculation(data.iloc[-1])
