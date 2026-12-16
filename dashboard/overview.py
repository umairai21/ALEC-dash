"""Overview page: how are all sites doing?"""

from datetime import date

import pandas as pd
import streamlit as st

from data import (REFRESH_SECONDS, age, energy, get_alerts, get_sites, month_by_site, number,
                  period_totals, query, today, year_comparison)
from drill import energy_drill
from maps import AMBER, GREEN, RED, SILVER, site_map
from ui import (STATUS, card, change, close_button, download, header, period_dropdown, ranking,
                show, status_badge, stop_without_data, table, year_bars)


def open_site(name: str) -> None:
    st.session_state["site"] = name
    st.session_state["go_to"] = "site_details.py"


def message(alerts) -> None:
    critical = alerts[alerts["severity"] == "critical"]
    if len(critical):
        st.error(f"**{len(critical)} urgent:** {critical['kind'].iloc[0].lower()} at "
                 f"{critical['site_name'].iloc[0]}. Open **Alerts** for details.",
                 icon=":material/error:")
    elif len(alerts):
        names = " and ".join(alerts["site_name"].unique()[:2])
        st.warning(f"**{len(alerts)} things to check** at {names}. Nothing urgent. "
                   "Open **Alerts** for details.", icon=":material/warning:")
    else:
        st.success("**All good.** No alerts at any site.", icon=":material/check_circle:")


def site_cards(sites, alerts) -> None:
    counts = alerts["system_key"].value_counts()
    for start in range(0, len(sites), 3):
        columns = st.columns(3)
        for column, site in zip(columns, sites.iloc[start:start + 3].itertuples()):
            with column, card(site.system_key):
                with st.container(horizontal=True, vertical_alignment="center"):
                    status_badge(site.status)
                    found = int(counts.get(site.system_key, 0))
                    if found:
                        st.badge(f"{found} to check", color="orange", icon=":material/warning:")
                st.markdown(f"#### {site.name}", help=f"Last data {age(site.data_age_minutes)}")
                now, so_far = st.columns(2)
                now.markdown(f":gray[Power now]  \n**{number(site.power_kw, 'kW')}**")
                so_far.markdown(f":gray[Today]  \n**{energy(site.today_kwh)}**")
                share = 0 if site.power_kw != site.power_kw else site.power_kw / site.kwp
                st.progress(min(max(share, 0.0), 1.0),
                            text=f":gray[{share:.0%} of its {site.kwp:,.0f} kWp size]")
                st.button("See details", key=f"open-{site.system_key}", width="stretch",
                          icon=":material/arrow_forward:", icon_position="right",
                          on_click=open_site, args=[site.name])


def status_map(sites, alerts) -> None:
    st.markdown("#### Where your sites are")
    st.caption(":material/touch_app: Click a site to open it. Green is fine, orange has something "
               "to check, red is urgent, and gray isn't updating. Larger circles are larger sites.")
    rows = []
    for site in sites.itertuples():
        found = alerts[alerts["system_key"] == site.system_key]
        if site.status == "Unknown":
            color = SILVER
        elif site.status == "Offline" or (found["severity"] == "critical").any():
            color = RED
        else:
            color = AMBER if len(found) else GREEN
        rows.append({
            "system_key": site.system_key, "color": color, "size": site.kwp / sites["kwp"].max(),
            "text": f"{STATUS[site.status][0]}\n{number(site.power_kw, 'kW')} now\n"
                    f"{energy(site.today_kwh)} today\n{len(found)} to check"})
    site_map("overview-map", pd.DataFrame(rows), lambda picked: open_site(picked["name"]))


def comparison_chart(period, sites) -> None:
    st.markdown("#### Best and worst sites")
    st.caption(":material/touch_app: Click a site to open it. Energy is divided by the size of "
               "the site, so large and small sites can be compared.")
    if period.start == today():
        data = sites.assign(**{"yield": sites["today_kwh"] / sites["kwp"]})
    else:
        data = query("""SELECT name, avg(specific_yield) AS yield FROM site_daily
                        WHERE day BETWEEN :start AND :end GROUP BY name""",
                     start=period.start, end=period.end)
    if data["yield"].notna().any():
        show(ranking(data, "yield", "kWh per kWp per day", pick=True, row_height=56), "overview-ranking",
             lambda picked: open_site(picked["name"]))
    else:
        st.info("No data for this period.")


def numbers_per_site(period, sites) -> None:
    rows = []
    for site in sites.itertuples():
        totals = period_totals(period, sites, site.system_key)
        rows.append({"Site": site.name, "Energy (kWh)": totals.kwh,
                     "Price per kWh (AED)": site.tariff, "Money saved (AED)": totals.aed,
                     "CO₂ avoided (kg)": totals.co2_kg})
    data = pd.DataFrame(rows).astype({"Price per kWh (AED)": float, "Money saved (AED)": float})
    whole = st.column_config.NumberColumn(format="localized", step=1)
    table(data, {"Energy (kWh)": st.column_config.ProgressColumn(
                     format="localized", min_value=0,
                     max_value=max(float(data["Energy (kWh)"].max()), 1.0)),
                 "Price per kWh (AED)": st.column_config.NumberColumn(format="%.2f"),
                 "Money saved (AED)": whole, "CO₂ avoided (kg)": whole})
    st.markdown("- **Energy** is the sum of the meter readings from VCOM.\n"
                "- **Money saved** is energy × price per kWh. Sites without a price stay empty.\n"
                "- **CO₂ avoided** comes from VCOM for finished days. For today it's worked out "
                "from the energy so far and the site's average until now.")
    download(data, f"sites {period.label.lower()}", "overview-numbers")


def year_comparison_card() -> None:
    st.markdown("#### Compared with the year before")
    new = query("""SELECT name, min(day) AS day FROM site_daily GROUP BY name
                   HAVING min(day) >= date_trunc('month', current_date) - interval '2 years'
                   ORDER BY name""")
    note = (f" {' and '.join(new['name'])} started during these two years, so the earlier months "
            "have less energy." if len(new) else "")
    st.caption(f":material/touch_app: Click a month to see each site.{note}")

    def open_month(picked: dict) -> None:
        st.session_state["overview-month"] = picked["id"]

    show(year_bars(year_comparison(""), pick=True), "overview-years", open_month)
    if st.session_state.get("overview-month"):
        month = date.fromisoformat(st.session_state["overview-month"])
        data = month_by_site(month)
        st.markdown(f"#### Each site in {month:%B %Y}")
        table(pd.DataFrame({
            "Site": data["name"], f"{month:%b %Y} (kWh)": data["latest"],
            f"{month:%b} {month.year - 1} (kWh)": data["before"],
            "Change": 100 * (data["latest"].astype(float) / data["before"].astype(float) - 1)}), {
            f"{month:%b %Y} (kWh)": st.column_config.NumberColumn(format="localized", step=1),
            f"{month:%b} {month.year - 1} (kWh)": st.column_config.NumberColumn(
                format="localized", step=1),
            "Change": st.column_config.NumberColumn(format="%+.0f%%")})
        close_button("overview-month")


@st.fragment(run_every=REFRESH_SECONDS)
def page() -> None:
    if st.session_state.get("go_to"):
        st.switch_page(st.session_state.pop("go_to"))
    sites, alerts = get_sites(), get_alerts()
    stop_without_data(sites)
    message(alerts)

    left, _ = st.columns([1, 2])
    with left:
        period = period_dropdown("overview")

    totals = period_totals(period, sites, "")
    priced = int(sites["tariff"].notna().sum())
    top = st.columns(4)
    top[0].metric("Power now", number(sites["power_kw"].sum(min_count=1), "kW"), border=True,
                  icon=":material/bolt:", height="stretch",
                  help="All sites together, at this moment.")
    top[1].metric(f"Energy, {period.label.lower()}", energy(totals.kwh), change(totals.change_pct),
                  border=True, icon=":material/solar_power:", height="stretch",
                  delta_description=period.before_label if totals.change_pct is not None else None)
    top[2].metric("Money saved", number(totals.aed, "AED"), border=True,
                  icon=":material/payments:", height="stretch",
                  help=f"Counts {priced} of {len(sites)} sites. The others need a price per kWh: "
                       "add them with TARIFFS in the .env file.")
    top[3].metric("CO₂ avoided", number(totals.co2_kg / 1000, "t", 1), border=True,
                  icon=":material/eco:", height="stretch")
    if priced < len(sites):
        st.caption(f"Money saved counts {priced} of {len(sites)} sites, because the others have "
                   "no price per kWh yet.")

    with st.expander("See these numbers per site, and how they're worked out"):
        numbers_per_site(period, sites)

    left, right = st.columns([3, 2])
    with left, card("map", height="stretch"):
        status_map(sites, alerts)
    with right, card("comparison", height="stretch"):
        comparison_chart(period, sites)
    with card("energy"):
        if not period.is_one_day:
            st.markdown("#### Energy of all sites")
        energy_drill("overview-energy", period, "", "All sites")

    st.subheader("Your sites", anchor=False)
    site_cards(sites, alerts)

    with card("years"):
        year_comparison_card()


header("Overview", "How all your solar sites are doing")
page()
