"""The map of all sites. Only the background comes from the internet (CARTO), so without a
connection the circles still show, on an empty background."""

import pandas as pd
import pydeck as pdk
import streamlit as st

from data import locations

GREEN, AMBER, RED, SILVER = [0, 138, 23], [244, 114, 48], [208, 48, 48], [138, 138, 138]


def site_map(key: str, details: pd.DataFrame, on_pick, height: int = 400) -> None:
    """One circle per site. 'details' needs system_key, color, size (0 to 1) and text."""
    data = locations().merge(details[["system_key", "color", "size", "text"]], on="system_key")
    data = data.sort_values("size", ascending=False)  # small circles are drawn on top
    if data.empty:
        st.info("The sites have no coordinates yet.")
        return
    data["radius"] = 7 + 15 * data["size"].fillna(0).clip(0, 1) ** 0.5
    # Labels of sites close together go above and below, so they don't overlap.
    data["shift"] = [[24, _label_shift(data, row)] for row in data.itertuples()]
    layers = [
        pdk.Layer("ScatterplotLayer", data, id="sites", get_position=["longitude", "latitude"],
                  get_fill_color="color", get_radius="radius", radius_units="'pixels'",
                  opacity=0.75, stroked=True, get_line_color=[255, 255, 255],
                  line_width_min_pixels=2, pickable=True, auto_highlight=True),
        pdk.Layer("TextLayer", data, id="names", get_position=["longitude", "latitude"],
                  get_text="name", get_size=13, get_color=[25, 25, 25],
                  font_family="'Arial, sans-serif'",
                  get_text_anchor="'start'", get_pixel_offset="shift",
                  background=True, get_background_color=[255, 255, 255, 210],
                  background_padding=[4, 2]),
    ]
    view = pdk.ViewState(latitude=float(data["latitude"].agg(["min", "max"]).mean()),
                         longitude=float(data["longitude"].agg(["min", "max"]).mean()) + 0.07,
                         zoom=9.6)
    deck = pdk.Deck(layers, initial_view_state=view, map_provider="carto", map_style="light",
                    tooltip={"html": "<b>{name}</b>\n{text}",
                             "style": {"backgroundColor": "#ffffff", "color": "#191919",
                                       "borderRadius": "8px", "fontSize": "13px",
                                       "whiteSpace": "pre-line"}})
    counter = f"{key}-clicks"
    widget = f"{key}-{st.session_state.setdefault(counter, 0)}"

    def clicked() -> None:
        picked = st.session_state[widget]["selection"]["objects"].get("sites")
        if picked:
            st.session_state[counter] += 1
            on_pick(picked[0])

    st.pydeck_chart(deck, height=height, key=widget, on_select=clicked)


def _label_shift(data: pd.DataFrame, site) -> int:
    close = data[(data["system_key"] != site.system_key)
                 & ((data["latitude"] - site.latitude).abs() < 0.03)
                 & ((data["longitude"] - site.longitude).abs() < 0.03)]
    if close.empty:
        return 0
    return -12 if site.latitude > close["latitude"].max() else 12
