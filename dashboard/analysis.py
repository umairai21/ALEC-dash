"""Analysis page: lost energy, inverters, trends and data quality."""

import altair as alt
import pandas as pd
import streamlit as st

from common import (BLUE, GRAY, STATUS_ICONS, collector_warning, energy, number, query,
                    show)

PERIODS = {"7 days": 7, "30 days": 30, "90 days": 90, "12 months": 365}


def two_series(data: pd.DataFrame, x: str, first: str, second: str, unit: str) -> alt.Chart:
    """Actual (blue) against expected (gray) on one axis."""
    long = data.melt(x, [first, second], "series", "value")
    hover = alt.selection_point(nearest=True, on="pointerover", fields=[x], empty=False)
    base = alt.Chart(long).encode(
        x=alt.X(f"{x}:T", title=None, axis=alt.Axis(grid=False, format="%d %b")),
        y=alt.Y("value:Q", title=unit),
        color=alt.Color("series:N", title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=[first, second], range=[BLUE, GRAY])))
    points = base.mark_point(filled=True, size=70).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip(f"{x}:T", title="Date", format="%d %b %Y"), "series:N",
                 alt.Tooltip("value:Q", title=unit, format=",.0f")]).add_params(hover)
    return (base.mark_line(strokeWidth=2) + points).properties(height=280)


def losses() -> None:
    period = st.segmented_control("Period", list(PERIODS), default="30 days") or "30 days"
    days = PERIODS[period]
    data = query("""SELECT name, sum(energy_kwh) AS actual, sum(expected_kwh) AS expected,
                           sum(lost_kwh) AS lost, sum(lost_aed) AS lost_aed
                    FROM site_losses WHERE day >= current_date - CAST(:days AS int)
                    GROUP BY name ORDER BY lost DESC""", days=days)
    if data.empty:
        st.info("Not enough history yet.")
        return
    left, right = st.columns(2)
    left.metric("Lost energy", energy(data["lost"].sum()))
    priced = int(data["lost_aed"].notna().sum())
    right.metric(f"Lost value ({priced} of {len(data)} sites)",
                 number(data["lost_aed"].sum(min_count=1), "AED"),
                 help="Only for sites with a known tariff. Add others with TARIFFS in .env.")
    st.dataframe(pd.DataFrame({
        "Site": data["name"], "Actual (kWh)": data["actual"], "Expected (kWh)": data["expected"],
        "Actual vs expected": 100 * data["actual"] / data["expected"],
        "Lost (kWh)": data["lost"],
        "Lost (AED)": data["lost_aed"].map(lambda aed: "no tariff" if pd.isna(aed) else number(aed)),
    }), hide_index=True, width="stretch", column_config={
        "Actual (kWh)": st.column_config.NumberColumn(format="localized", step=1),
        "Expected (kWh)": st.column_config.NumberColumn(format="localized", step=1),
        "Actual vs expected": st.column_config.NumberColumn(format="%.0f%%"),
        "Lost (kWh)": st.column_config.NumberColumn(format="localized", step=1),
    })
    st.caption("Expected = site size × satellite sunlight × what this site normally produces for "
               "that sunlight (its middle value over the last year). It's an estimate. Only days "
               "at least 10% below expected count as lost.")
    name = st.selectbox("Site", data["name"])
    daily = query("""SELECT name, day, energy_kwh AS "Actual", expected_kwh AS "Expected"
                     FROM site_losses WHERE day >= current_date - CAST(:days AS int)
                     ORDER BY day""", days=days)
    show(two_series(daily[daily["name"] == name], "day", "Actual", "Expected", "kWh per day"))


def forecast() -> None:
    st.caption("VCOM has a simulated yield for some sites only. Finished months of this year.")
    data = query("""
        SELECT s.name, e.month, e.kwh AS expected, sum(d.energy_kwh) AS actual
        FROM monthly_expected e JOIN sites s USING (source, system_key)
        JOIN site_daily d ON d.source = e.source AND d.system_key = e.system_key
                         AND date_trunc('month', d.day::timestamp) = e.month
        WHERE e.month >= date_trunc('year', now()) AND e.month < date_trunc('month', now())
        GROUP BY 1, 2, 3 ORDER BY 1, 2""")
    if data.empty:
        st.info("No simulated yields available.")
        return
    table = data.assign(pct=100 * data["actual"] / data["expected"],
                        label=data["month"].dt.strftime("%b"))
    st.dataframe(table.pivot(index="name", columns="label", values="pct")
                 [table["label"].drop_duplicates()].rename_axis("Actual as % of VCOM's estimate"),
                 width="stretch", column_config={
                     label: st.column_config.NumberColumn(format="%.0f%%")
                     for label in table["label"].unique()})
    st.caption("Large differences in every winter month suggest that VCOM's simulation is set up "
               "wrongly, not that the sites do unusually well.")


def inverters() -> None:
    st.caption("Average daily energy per kWp over the last 7 full days, compared with the site's "
               "middle inverter. Sites with one inverter can't be compared.")
    data = query("SELECT * FROM inverter_performance ORDER BY pct_of_median NULLS LAST")
    st.dataframe(pd.DataFrame({
        "Site": data["site_name"], "Inverter": data["name"],
        "Status": data["status"].map(STATUS_ICONS).fillna("⚪ Unknown"),
        "kWh/kWp per day": data["daily_yield"], "Site typical": data["median_yield"],
        "% of typical": data["pct_of_median"], "Last energy": data["last_energy_day"],
    }), hide_index=True, width="stretch", column_config={
        "kWh/kWp per day": st.column_config.NumberColumn(format="%.2f"),
        "Site typical": st.column_config.NumberColumn(format="%.2f"),
        "% of typical": st.column_config.NumberColumn(format="%.0f%%"),
        "Last energy": st.column_config.DateColumn(format="D MMM YYYY"),
    })


def trends() -> None:
    st.caption("Change per month over the last 60 days, without outage days. Falling output for "
               "the same sunlight can mean dust on the panels. Season and weather also play a "
               "part, so treat small changes as noise. Sites with too few normal days show no trend.")
    data = query("""SELECT s.name, t.days_used, t.output_pct_per_month, t.sensor_pct_per_month
                    FROM sites s LEFT JOIN site_trends t USING (source, system_key)
                    ORDER BY t.output_pct_per_month""")
    st.dataframe(pd.DataFrame({
        "Site": data["name"], "Output for same sunlight": data["output_pct_per_month"],
        "Sensor vs satellite": data["sensor_pct_per_month"], "Days used": data["days_used"],
    }), hide_index=True, width="stretch", column_config={
        "Output for same sunlight": st.column_config.NumberColumn(format="%+.1f%%"),
        "Sensor vs satellite": st.column_config.NumberColumn(
            format="%+.1f%%", help="A steady fall means the site's sensor is dirty or failing"),
    })


def quality() -> None:
    st.caption("Last 30 full days. 'Sensor vs satellite' is normally 70 to 100% here in "
               "winter; far lower means a faulty or dirty sensor.")
    data = query("""
        SELECT name, avg(completeness_pct) AS received,
               count(*) FILTER (WHERE completeness_pct < 95) AS gap_days,
               count(*) FILTER (WHERE pr > 110) AS impossible_pr,
               100 * avg(sensor_ratio) AS sensor
        FROM site_daily WHERE day >= current_date - 30
        GROUP BY name ORDER BY name""")
    st.dataframe(pd.DataFrame({
        "Site": data["name"], "Readings received": data["received"],
        "Days with gaps": data["gap_days"], "Days with PR above 110%": data["impossible_pr"],
        "Sensor vs satellite": data["sensor"],
    }), hide_index=True, width="stretch", column_config={
        "Readings received": st.column_config.NumberColumn(format="%.1f%%"),
        "Sensor vs satellite": st.column_config.NumberColumn(format="%.0f%%"),
    })


st.title("Analysis")
collector_warning(query("SELECT * FROM site_now"))
for tab, content in zip(st.tabs(["Lost energy", "Inverters", "Trends", "VCOM estimate",
                                 "Data quality"]),
                        (losses, inverters, trends, forecast, quality)):
    with tab:
        content()
