"""Overview page: how are all sites doing?"""

import streamlit as st

from data import (REFRESH_SECONDS, age, energy, energy_history, get_alerts, get_sites, number,
                  period_totals, power_curve, query, today, year_comparison)
from ui import (card, change, curve, energy_bars, header, period_dropdown, ranking, show,
                status_badge, stop_without_data, year_bars)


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


def energy_chart(period) -> None:
    if period.is_one_day:
        st.markdown(f"#### Power, {period.start:%A %d %B}")
        data = power_curve(period.start, "")
        if data.empty:
            st.info("No detailed data for this day.")
        else:
            show(curve(data, "kw", "kW", day=period.start, height=270))
        return
    st.markdown(f"#### Energy, {period.label.lower()}")
    data, time_format = energy_history(period, "")
    if data.empty:
        st.info("No finished days in this period yet.")
    else:
        show(energy_bars(data, time_format, height=270))


def comparison_chart(period, sites) -> None:
    st.markdown("#### Best and worst sites", help="Energy divided by the size of each site, so "
                "large and small sites can be compared fairly.")
    if period.start == today():
        data = sites.assign(**{"yield": sites["today_kwh"] / sites["kwp"]})
    else:
        data = query("""SELECT name, avg(specific_yield) AS yield FROM site_daily
                        WHERE day BETWEEN :start AND :end GROUP BY name""",
                     start=period.start, end=period.end)
    if data["yield"].notna().any():
        show(ranking(data, "yield", "kWh per kWp per day"))
    else:
        st.info("No data for this period.")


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

    left, right = st.columns([3, 2])
    with left, card("energy", height="stretch"):
        energy_chart(period)
    with right, card("comparison", height="stretch"):
        comparison_chart(period, sites)

    st.subheader("Your sites", anchor=False)
    site_cards(sites, alerts)

    with card("years"):
        st.markdown("#### Compared with the year before")
        new = query("""SELECT name, min(day) AS day FROM site_daily GROUP BY name
                       HAVING min(day) >= date_trunc('month', current_date) - interval '2 years'
                       ORDER BY name""")
        if len(new):
            st.caption(f"{' and '.join(new['name'])} started during these two years, so the "
                       "earlier months have less energy.")
        show(year_bars(year_comparison("")))


header("Overview", "How all your solar sites are doing")
page()
