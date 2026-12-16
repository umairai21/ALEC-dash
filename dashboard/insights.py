"""Insights page: the answers to the most useful questions, with charts."""

import pandas as pd
import streamlit as st

import explain
from data import (ALL_SITES, Period, energy, get_sites, inverter_days, number, query, site_key,
                  weekly_output)
from drill import energy_drill, open_day, picked_day
from maps import AMBER, GREEN, RED, site_map
from ui import (INVERTER_STATUS, card, close_button, download, header, inverter_map, output_line,
                period_dropdown, ranking, show, stop_without_data, table)

LONG_PERIODS = ["Last 7 days", "Last 30 days", "Last 90 days", "This month", "Last month",
                "This year", "Last 12 months", "Choose dates"]
WHOLE = st.column_config.NumberColumn(format="localized", step=1)
PERCENT = st.column_config.NumberColumn(format="%.0f%%")


def answer(text: str) -> None:
    st.info(text, icon=":material/lightbulb:")


@st.fragment
def lost_energy() -> None:
    left, _ = st.columns([1, 2])
    with left:
        period = period_dropdown("lost", "Last 90 days", LONG_PERIODS)
    data = query("""SELECT name, system_key, sum(energy_kwh) AS actual, sum(expected_kwh) AS expected,
                           sum(lost_kwh) AS lost, sum(lost_aed) AS aed
                    FROM site_losses WHERE day BETWEEN :start AND :end
                    GROUP BY name, system_key ORDER BY lost DESC""", start=period.start, end=period.end)
    if data.empty:
        st.info("No finished days in this period.")
        return
    lost, worst = data["lost"].sum(), data.iloc[0]
    if lost < 1:
        answer("**Nothing was lost.** Output was normal for the amount of sunlight.")
    else:
        answer(f"**About {energy(lost)} was lost.** {worst['name']} lost the most: "
               f"{energy(worst['lost'])}, or {100 * worst['lost'] / lost:.0f}% of the total.")

    def open_site(picked: dict) -> None:
        st.session_state["lost-site"] = picked["name"]

    left, right = st.columns([2, 3])
    with left, card("lost-sites", height="stretch"):
        st.markdown("#### Lost energy per site")
        st.caption(":material/touch_app: Click a site, here or on the map, to look inside it.")
        large = worst["lost"] >= 10_000
        show(ranking(data.assign(lost=data["lost"] / (1000 if large else 1)), "lost",
                     "MWh lost" if large else "kWh lost", 1 if large else 0, pick=True, row_height=56),
             "lost-ranking", open_site)
    with right, card("lost-map", height="stretch"):
        st.markdown("#### Where it was lost")
        st.caption("Larger circles lost more. Green lost under 3% of its expected energy, orange "
                   "3 to 10%, and red more than 10%.")
        share = data["lost"] / data["expected"]
        site_map("lost-map", data.assign(
            size=data["lost"] / max(lost, 1),
            color=[RED if part >= 0.1 else AMBER if part >= 0.03 else GREEN for part in share],
            text=[f"{energy(kwh)} lost\n{part:.0%} of expected"
                  for kwh, part in zip(data["lost"], share)]), open_site)

    chosen = st.session_state.get("lost-site")
    if chosen not in set(data["name"]):
        chosen = None
    with card("lost-time"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"#### Actual and expected energy: {chosen or 'all sites'}")
            if chosen:
                st.button("Show all sites", icon=":material/arrow_back:",
                          on_click=lambda: st.session_state.pop("lost-site", None))
        energy_drill("lost-energy", period,
                     site_key(data, chosen) if chosen else "", chosen or ALL_SITES)
    with st.expander("How we worked this out, step by step"):
        example = explain.site_choice("lost", list(data["name"]), chosen or worst["name"])
        explain.lost_energy(site_key(data, example), period)
    with st.expander("See the numbers"):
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


@st.fragment
def inverters() -> None:
    data = query("SELECT *, name AS inverter FROM inverter_performance "
                 "ORDER BY pct_of_median NULLS LAST, site_name")
    silent, weak = data[data["status"] == "No data"], data[data["status"] == "Low"]
    if len(silent) or len(weak):
        parts = [f"{row.inverter} at {row.site_name} {text}"
                 for rows, text in ((silent, "isn't reporting"), (weak, "is weak"))
                 for row in rows.itertuples()]
        answer(f"**{len(parts)} of {len(data)} need a look now:** {'; '.join(parts[:4])}.")
    else:
        answer(f"**All fine now.** None of the {len(data)} inverters is weak or silent.")
    st.caption(":material/touch_app: The last 90 days. Click a day to open it. Darker blue means "
               "more energy, and orange means the inverter made nothing that day.")
    sites, days = get_sites(), inverter_days("")
    for index, (name, rows) in enumerate(days.groupby("name", sort=False)):
        if index % 2 == 0:
            columns = st.columns(2)
        with columns[index % 2], card(f"map-{index}", height="stretch"):
            st.markdown(f"**{name}**")
            show(inverter_map(rows, days["yield"].max(), pick=True), f"inverters-{index}",
                 open_day("inverters", site_key(sites, name), name))
    picked_day("inverters")
    with st.expander("How we worked this out, step by step"):
        names = list(sites["name"])
        default = data["site_name"].iloc[0] if len(silent) or len(weak) else names[0]
        explain.inverters(site_key(sites, explain.site_choice("inverters", names, default)))
    with st.expander("See the numbers"):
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


@st.fragment
def dust() -> None:
    data = query("""SELECT s.name, s.system_key, t.output_pct_per_month AS output
                    FROM sites s LEFT JOIN site_trends t USING (source, system_key)
                    ORDER BY s.kwp DESC""")
    falling = data[data["output"] < -5]
    if len(falling):
        answer(f"**Possibly at {', '.join(falling['name'])}.** Output for the same sunlight is "
               "falling by more than 5% a month.")
    else:
        answer("**No clear sign of it.** No site is losing more than 5% a month for the same "
               "amount of sunlight.")
    st.caption("Each week of the last year, compared with what the site normally makes with the "
               "same sunlight (100%). A slow fall can mean dust. A sudden drop usually means "
               "equipment was off. Season and weather also play a part.")
    st.caption(":material/touch_app: Click a point to see the days of that week.")
    weeks = weekly_output("")

    def open_week(name: str):
        def opened(picked: dict) -> None:
            st.session_state["dust-week"] = (name, picked["id"])
        return opened

    for start in range(0, len(data), 3):
        for column, site in zip(st.columns(3), data.iloc[start:start + 3].itertuples()):
            with column, card(f"dust-{site.Index}", height="stretch"):
                st.markdown(f"**{site.name}**")
                rows = weeks[weeks["name"] == site.name]
                if rows.empty:
                    st.info("Not enough data yet.")
                else:
                    show(output_line(rows, pick=True), f"dust-{site.Index}", open_week(site.name))
                st.caption("Not enough normal days for a trend" if pd.isna(site.output) else
                           f"{site.output:+.1f}% a month over the last 60 days, without days when "
                           "equipment was off")
    if st.session_state.get("dust-week"):
        name, week = st.session_state["dust-week"]
        start = pd.Timestamp(week).date()
        with card("dust-days"):
            st.markdown(f"#### {name}, the week of {start:%d %B %Y}")
            close_button("dust-week")
            energy_drill("dust-energy", Period("that week", start,
                                               start + pd.Timedelta(days=6)),
                         site_key(data, name), name)
    with st.expander("How we worked this out, step by step"):
        names = list(data["name"])
        default = falling["name"].iloc[0] if len(falling) else names[0]
        explain.trend(site_key(data, explain.site_choice("dust", names, default)))


@st.fragment
def data_quality() -> None:
    data = query("""
        SELECT name, system_key, avg(completeness_pct) AS received,
               count(*) FILTER (WHERE pr > 110) AS impossible_pr,
               100 * avg(sensor_ratio) AS sensor
        FROM site_daily WHERE day >= current_date - 30 GROUP BY 1, 2 ORDER BY name""")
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
    with st.expander("How we worked this out, step by step"):
        default = bad["name"].iloc[0] if len(bad) else data["name"].iloc[0]
        key = site_key(data, explain.site_choice("quality", list(data["name"]), default))
        explain.sensor(key)
        explain.readings(key)


def vcom_estimate() -> None:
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
    st.markdown(f"**Don't rely on it.** VCOM has an estimate for only {data['name'].nunique()} of the "
           "sites, and it looks far too low in winter. Use the expected energy at the top of this page instead.")
    view = data.assign(percent=100 * data["actual"] / data["expected"],
                       label=data["month"].dt.strftime("%b"))
    months = list(view["label"].drop_duplicates())
    table(view.pivot(index="name", columns="label", values="percent")[months]
          .rename_axis("Site").reset_index(), {month: PERCENT for month in months})
    st.caption("Actual energy as a percentage of VCOM's estimate, per month of this year.")


header("Insights", "What the data says about your sites")
stop_without_data(get_sites())
for title, section in {
    "How much energy did we lose?": lost_energy,
    "Are the inverters working?": inverters,
    "Are the panels getting dusty?": dust,
    "Can I trust the data?": data_quality,
}.items():
    st.subheader(title, anchor=False, divider="gray")
    section()
with st.expander("Is VCOM's own estimate right?"):
    vcom_estimate()
