"""Insights page: pick a question, get an answer, then the numbers behind it."""

import pandas as pd
import streamlit as st

from data import ALL_SITES, energy, energy_history, get_sites, number, query, site_key
from ui import (INVERTER_STATUS, card, download, energy_bars, header, period_dropdown, show,
                site_dropdown, stop_without_data, table)

LONG_PERIODS = ["Last 7 days", "Last 30 days", "Last 90 days", "This month", "Last month",
                "This year", "Last 12 months", "Choose dates"]
WHOLE = st.column_config.NumberColumn(format="localized", step=1)
PERCENT = st.column_config.NumberColumn(format="%.0f%%")


def answer(text: str) -> None:
    st.info(text, icon=":material/lightbulb:")


def lost_energy(sites: pd.DataFrame) -> None:
    left, middle, _ = st.columns([1.4, 1, 0.6])
    with left:
        site = site_dropdown(sites, "lost")
    with middle:
        period = period_dropdown("lost", "Last 30 days", LONG_PERIODS)
    key = site_key(sites, site)
    data = query("""SELECT name, sum(energy_kwh) AS actual, sum(expected_kwh) AS expected,
                           sum(lost_kwh) AS lost, sum(lost_aed) AS aed
                    FROM site_losses WHERE day BETWEEN :start AND :end
                      AND (:key = '' OR system_key = :key)
                    GROUP BY name ORDER BY lost DESC""",
                 start=period.start, end=period.end, key=key)
    if data.empty:
        st.info("No finished days in this period.")
        return
    lost, worst = data["lost"].sum(), data.iloc[0]
    if lost < 1:
        answer("**Nothing was lost.** Output was normal for the amount of sunlight.")
    elif key or len(data) == 1:
        answer(f"**{worst['name']} lost about {energy(lost)}**, which is "
               f"{100 * lost / worst['expected']:.0f}% of what it should have made.")
    else:
        answer(f"**About {energy(lost)} was lost.** {worst['name']} lost the most: "
               f"{energy(worst['lost'])}, or {100 * worst['lost'] / lost:.0f}% of the total.")
    with card("lost-chart"):
        st.markdown("#### Actual and expected energy")
        history, time_format = energy_history(period, key)
        show(energy_bars(history, time_format))
    with card("lost-table"):
        view = pd.DataFrame({
            "Site": data["name"], "Actual (kWh)": data["actual"],
            "Expected (kWh)": data["expected"],
            "Actual vs expected": 100 * data["actual"] / data["expected"],
            "Lost (kWh)": data["lost"],
            "Lost (AED)": data["aed"].map(lambda aed: "no price set" if pd.isna(aed)
                                          else number(aed))})
        table(view, {"Actual (kWh)": WHOLE, "Expected (kWh)": WHOLE, "Lost (kWh)": WHOLE,
                     "Actual vs expected": PERCENT})
        download(view, "lost energy")
    with st.expander("How is this worked out?"):
        st.markdown("Expected energy is the site's size × satellite sunlight × what the site "
                    "normally makes with that sunlight (its middle value over the last year). "
                    "Only days at least 10% below expected count as lost. It's an estimate: "
                    "season, dust and weather also play a part.")


def inverters(sites: pd.DataFrame) -> None:
    left, _ = st.columns([1.4, 1.6])
    with left:
        site = site_dropdown(sites, "inverters")
    data = query("SELECT *, name AS inverter FROM inverter_performance "
                 "ORDER BY pct_of_median NULLS LAST, site_name")
    if site != ALL_SITES:
        data = data[data["site_name"] == site]
    silent, weak = data[data["status"] == "No data"], data[data["status"] == "Low"]
    if len(silent) or len(weak):
        parts = [f"{row.inverter} at {row.site_name} {text}"
                 for rows, text in ((silent, "isn't reporting"), (weak, "is weak"))
                 for row in rows.itertuples()]
        answer(f"**{len(parts)} of {len(data)} need a look:** {'; '.join(parts[:4])}.")
    else:
        answer(f"**No.** None of the {len(data)} inverters is weak or silent.")
    with card("inverter-table"):
        view = pd.DataFrame({
            "Site": data["site_name"], "Inverter": data["inverter"],
            "Status": data["status"].map(INVERTER_STATUS),
            "Compared with the others": data["pct_of_median"].clip(0, 120),
            "kWh per kWp per day": data["daily_yield"],
            "Last produced": data["last_energy_day"]})
        table(view, {
            "Compared with the others": st.column_config.ProgressColumn(
                format="%.0f%%", min_value=0, max_value=120),
            "kWh per kWp per day": st.column_config.NumberColumn(format="%.2f"),
            "Last produced": st.column_config.DateColumn(format="D MMM YYYY")})
        st.caption("Over the last 7 finished days. 100% is the typical inverter at the same site. "
                   "Sites with only one inverter can't be compared.")
        download(view, "inverters")


def dust(_: pd.DataFrame) -> None:
    data = query("""SELECT s.name, t.days_used, t.output_pct_per_month AS output
                    FROM sites s LEFT JOIN site_trends t USING (source, system_key)
                    ORDER BY t.output_pct_per_month""")
    falling = data[data["output"] < -5]
    if len(falling):
        answer(f"**Possibly at {', '.join(falling['name'])}.** Output for the same sunlight is "
               "falling by more than 5% a month.")
    else:
        answer("**No clear sign of it.** No site is losing more than 5% a month for the same "
               "amount of sunlight.")
    with card("dust-table"):
        def verdict(change):
            if pd.isna(change):
                return "⚪ Not enough normal days"
            return "🟡 Check the panels" if change < -5 else "🟢 Fine"
        table(pd.DataFrame({
            "Site": data["name"], "Result": data["output"].map(verdict),
            "Change per month": data["output"], "Days used": data["days_used"],
        }), {"Change per month": st.column_config.NumberColumn(format="%+.1f%%")})
        st.caption("Based on the last 60 days, without days when equipment was off. Season and "
                   "weather also play a part, so ignore small changes.")


def data_quality(_: pd.DataFrame) -> None:
    data = query("""
        SELECT name, avg(completeness_pct) AS received,
               count(*) FILTER (WHERE pr > 110) AS impossible_pr,
               100 * avg(sensor_ratio) AS sensor
        FROM site_daily WHERE day >= current_date - 30 GROUP BY name ORDER BY name""")
    bad = data[(data["sensor"] < 60) | (data["sensor"] > 140) | (data["impossible_pr"] > 0)]
    gaps = data[data["received"] < 95]
    if bad.empty and gaps.empty:
        answer("**Yes.** All sites send complete data and their sensors look right.")
    else:
        problems = [f"the sunlight sensor at {name} is wrong" for name in bad["name"]]
        problems += [f"{name} has missing readings" for name in gaps["name"]]
        answer(f"**Mostly, but {'; '.join(problems)}.**")
    with card("quality-table"):
        is_bad = data["name"].isin(bad["name"])
        table(pd.DataFrame({
            "Site": data["name"], "Readings received": data["received"],
            "Sunlight sensor": is_bad.map({True: "🔴 Wrong", False: "🟢 Looks right"}),
            "Sensor vs satellite": data["sensor"],
            "Days with impossible PR": data["impossible_pr"],
        }), {"Readings received": st.column_config.NumberColumn(format="%.1f%%"),
             "Sensor vs satellite": PERCENT})
        st.caption("Over the last 30 finished days. Sensors normally show 70 to 100% of the "
                   "satellite value in winter. A PR above 110% isn't possible.")


def vcom_estimate(_: pd.DataFrame) -> None:
    data = query("""
        SELECT s.name, e.month, e.kwh AS expected, sum(d.energy_kwh) AS actual
        FROM monthly_expected e JOIN sites s USING (source, system_key)
        JOIN site_daily d ON d.source = e.source AND d.system_key = e.system_key
                         AND date_trunc('month', d.day::timestamp) = e.month
        WHERE e.month >= date_trunc('year', now()) AND e.month < date_trunc('month', now())
        GROUP BY 1, 2, 3 ORDER BY 1, 2""")
    if data.empty:
        st.info("VCOM has no estimates for the finished months of this year.")
        return
    answer(f"**Don't rely on it.** VCOM has an estimate for only {data['name'].nunique()} of the "
           "sites, and it looks far too low in winter. Use the lost energy question instead.")
    view = data.assign(percent=100 * data["actual"] / data["expected"],
                       label=data["month"].dt.strftime("%b"))
    months = list(view["label"].drop_duplicates())
    with card("estimate-table"):
        table(view.pivot(index="name", columns="label", values="percent")[months]
              .rename_axis("Site").reset_index(), {month: PERCENT for month in months})
        st.caption("Actual energy as a percentage of VCOM's estimate, per month of this year.")


QUESTIONS = {
    "How much energy did we lose?": lost_energy,
    "Are any inverters underperforming?": inverters,
    "Are the panels getting dusty?": dust,
    "Can I trust the data?": data_quality,
    "Is VCOM's own estimate right?": vcom_estimate,
}

header("Insights", "Choose a question to see the answer and the numbers behind it")
all_sites = get_sites()
stop_without_data(all_sites)
question = st.selectbox("What do you want to know?", list(QUESTIONS), key="question")
QUESTIONS[question](all_sites)
