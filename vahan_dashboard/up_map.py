"""Uttar Pradesh district-level growth choropleth.

District boundaries come from a third-party public dataset (not something
Vahan itself provides): udit-001/india-maps-data on GitHub, saved locally
at data/up_districts.geojson (75 features, one per current UP district,
post-2011 official names e.g. "Prayagraj" not "Allahabad").

Our own RTO -> District mapping (dealer_mapping.py / data/up_rto_dealer_mapping.csv)
uses whatever district label the organization's dealership sheet used,
which is often the RTO's home town rather than the technical revenue
district name (e.g. "NOIDA" rather than "Gautam Buddha Nagar", "ORAI"
rather than "Jalaun", "PADRAUNA" rather than "Kushinagar") -- that file is
left exactly as given, since it's the org's own convention. DISTRICT_ALIASES
below is a SEPARATE translation layer, used only to join onto the GeoJSON's
district property; it does not change what's displayed in the RTO/Dealership
tables.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from vahan_dashboard import config, dealer_mapping

GEOJSON_PATH = "data/up_districts.geojson"

# our up_rto_dealer_mapping.csv "district" value (any case) -> the GeoJSON's
# properties.district value it actually corresponds to. Only needed where
# our org's town-based label differs from the district's official name;
# straightforward matches (e.g. "AGRA" -> "Agra") are resolved automatically
# by case/whitespace-insensitive comparison, no entry needed here.
DISTRICT_ALIASES = {
    "AKBARPUR": "Ambedkar Nagar",
    "BADAUN": "Budaun",
    "BULANDSHAHAR": "Bulandshahr",
    "FATHEHPUR": "Fatehpur",
    "FEROZABAD": "Firozabad",
    "JPNAGAR": "Amroha",
    "LAKHIMPUR": "Lakhimpur Kheri",
    "NOIDA": "Gautam Buddha Nagar",
    "ORAI": "Jalaun",
    "PADRAUNA": "Kushinagar",
    "RAIBAREILLY": "Rae Bareli",
    "SAHJAHANPUR": "Shahjahanpur",
    "SHRAVASTI": "Shrawasti",
}


def _norm(s: str) -> str:
    return s.strip().upper().replace(" ", "")


def load_up_geojson() -> dict | None:
    path = Path(GEOJSON_PATH)
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _geo_district_lookup(geojson: dict) -> dict[str, str]:
    """normalized name -> exact properties.district string as it appears in
    the GeoJSON (locations passed to plotly must match this exactly).
    """
    return {
        _norm(feat["properties"]["district"]): feat["properties"]["district"]
        for feat in geojson["features"]
    }


def to_geo_district(our_district: str, geo_lookup: dict[str, str]) -> str | None:
    aliased = DISTRICT_ALIASES.get(our_district.strip().upper(), our_district)
    return geo_lookup.get(_norm(aliased))


def compute_district_growth(
    rto_maker_df: pd.DataFrame, dealer_map: pd.DataFrame,
    col_codes: list[str], current: tuple[str, str], yoy: tuple[str, str],
) -> pd.DataFrame:
    """YoY growth per district, segment-aware: sums every mapped RTO's ALL
    MAKERS' registrations (rto_maker_df is per-RTO Maker x Vehicle Category
    month drill-down data, see jobs.fetch_up_rto_maker_data) for the given
    vehicle-category code(s) -- col_codes=["LMV"] for Personal, ["LGV"] for
    Commercial, ["LMV","LGV"] for both combined (mirrors the dashboard's
    "All" segment choice, which everywhere else means Personal+Commercial,
    not literally every vehicle category Vahan has). current/yoy are
    (year, month) tuples picking which of the fetched snapshots to compare.
    Returns columns: district, sub_state, current, prior, growth_pct --
    always for every district; the sub-state toggle in the UI only changes
    which ones are highlighted vs greyed out (see
    build_growth_choropleth's active_districts), not what's computed.
    """
    df = rto_maker_df[rto_maker_df["col_label"].str.upper().isin(col_codes)]
    df = dealer_mapping.apply_dealer_mapping_by_rto_col(df, dealer_map)
    df = df[df["district"] != "(unmapped)"]

    def snapshot(period: tuple[str, str]) -> pd.Series:
        yr, mo = period
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        return snap.groupby("district")["value"].sum()

    cur = snapshot(current)
    prior = snapshot(yoy)
    sub_state_by_district = df.groupby("district")["sub_state"].first()

    district_agg = pd.DataFrame({"current": cur, "prior": prior}).fillna(0)
    district_agg["sub_state"] = sub_state_by_district
    district_agg = district_agg.reset_index().rename(columns={"index": "district"})
    district_agg["growth_pct"] = district_agg.apply(
        lambda r: ((r["current"] - r["prior"]) / r["prior"] * 100) if r["prior"] else None,
        axis=1,
    )
    return district_agg


_GREY = "#d3d3d3"


def build_growth_choropleth(
    district_growth_df: pd.DataFrame, geojson: dict, title: str,
    active_districts: set[str] | None = None,
) -> tuple[go.Figure | None, list[str]]:
    """Green = growth, red = degrowth, diverging around 0%. Districts with
    no resolvable GeoJSON match or no prior-year data to compare against
    are left uncolored (gray) rather than silently dropped, so gaps are
    visible instead of misleading.

    active_districts, if given, is the set of district labels (matching
    district_growth_df's "district" column) to color by growth; every
    other district still gets drawn (so the state outline stays whole when
    a sub-state is selected) but in a flat indicative grey, boundary and
    all, with a hover note instead of a YoY figure. None means "everything
    is active" (no greying) -- the "All" sub-state case.
    """
    geo_lookup = _geo_district_lookup(geojson)
    df = district_growth_df.copy()
    df["geo_district"] = df["district"].apply(lambda d: to_geo_district(d, geo_lookup))
    unresolved = sorted(df.loc[df["geo_district"].isna(), "district"].unique())
    df = df.dropna(subset=["geo_district"])
    if df.empty:
        return None, unresolved

    is_active = (
        df["district"].isin(active_districts) if active_districts is not None
        else pd.Series(True, index=df.index)
    )
    active_df = df[is_active & df["growth_pct"].notna()].copy()
    grey_df = df[~is_active | df["growth_pct"].isna()]

    fig = go.Figure()
    if not grey_df.empty:
        fig.add_trace(go.Choropleth(
            geojson=geojson, locations=grey_df["geo_district"], z=[0] * len(grey_df),
            featureidkey="properties.district",
            colorscale=[[0, _GREY], [1, _GREY]], showscale=False,
            marker_line_color="white", marker_line_width=0.5,
            customdata=grey_df[["district"]],
            hovertemplate="<b>%{customdata[0]}</b><br>(outside selected sub-state)<extra></extra>",
        ))
    if not active_df.empty:
        # Round explicitly rather than trusting the hovertemplate's :+.1f
        # spec -- that format spec is silently ignored for choropleth z
        # values in some Plotly versions, showing full float precision.
        active_df["growth_pct"] = active_df["growth_pct"].round(1)
        bound = max(abs(active_df["growth_pct"].min()), abs(active_df["growth_pct"].max()), 1)
        fig.add_trace(go.Choropleth(
            geojson=geojson, locations=active_df["geo_district"], z=active_df["growth_pct"],
            featureidkey="properties.district",
            colorscale="RdYlGn", zmin=-bound, zmax=bound, zmid=0,
            marker_line_color="white", marker_line_width=0.5,
            colorbar_title="YoY %",
            customdata=active_df[["district", "current", "prior"]],
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "YoY: %{z:+.1f}%<br>"
                "This year: %{customdata[1]:,.0f}<br>"
                "Last year: %{customdata[2]:,.0f}<extra></extra>"
            ),
        ))
    fig.update_geos(fitbounds="locations", visible=False)
    fig.update_layout(title=title, margin=dict(l=0, r=0, t=40, b=0), height=550)
    return fig, unresolved
