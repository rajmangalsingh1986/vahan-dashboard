"""Streamlit dashboard for scraped Vahan registration data.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import os
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from vahan_dashboard import config, dealer_mapping, growth, jobs, storage, up_map

st.set_page_config(page_title="Vahan Registration Dashboard", layout="wide")
st.title("Vahan Vehicle Registration Dashboard")

_GROWTH_GREEN = "#1a7f37"
_GROWTH_RED = "#cf222e"


def style_growth(df: pd.DataFrame, cols: list[str]):
    """Color growth/degrowth columns green/red (positive/negative) via a
    pandas Styler -- applies on top of, not instead of, column_config's
    number formatting when passed to st.dataframe.
    """
    def _color(v):
        if v is None or (isinstance(v, (int, float)) and pd.isna(v)):
            return ""
        if v > 0:
            return f"color: {_GROWTH_GREEN}"
        if v < 0:
            return f"color: {_GROWTH_RED}"
        return ""

    present = [c for c in cols if c in df.columns]
    return df.style.map(_color, subset=present) if present else df

# ---------------------------------------------------------------------------
# Deploy mode: set DEPLOYED = true in this app's Streamlit Cloud secrets to
# switch to view-only mode (see README's Deployment section). Playwright
# browser automation is unreliable on Streamlit Community Cloud's
# resource-constrained, ephemeral containers, and data/vahan.db is
# intentionally excluded from the repo (it's ~150MB+ and grows unbounded,
# not something to commit) -- so the deployed instance has no way to
# scrape and starts with no data. Refresh data locally as usual
# (fetch_data.py / the Fetch now button below when not deployed), then
# upload the resulting data/vahan.db through the "Load data snapshot"
# uploader to update the deployed app. The uploaded file lives only in
# that container's ephemeral storage -- it's lost whenever Streamlit Cloud
# restarts the app (e.g. after a period of inactivity), so re-upload after
# a restart if the dashboard comes back empty.
# ---------------------------------------------------------------------------
try:
    IS_DEPLOYED = bool(st.secrets.get("DEPLOYED", False))
except Exception:
    IS_DEPLOYED = False

with st.sidebar:
    if not IS_DEPLOYED:
        st.header("Fetch fresh data")
        st.caption(
            "Pulls current data live from the Vahan public dashboard. "
            "Per-state drill-down runs 7 report fetches per state (RTO, Maker, "
            "segment and fuel breakdowns, with monthly ones fetched for this "
            "year and last year to support growth figures), so selecting many "
            "states will take a while."
        )

        fetch_scope = st.radio(
            "Scope", ["National only (fast)", "Selected states (RTO-wise)", "Both"],
            index=0,
        )

        selected_states = []
        if fetch_scope != "National only (fast)":
            selected_states = st.multiselect(
                "States",
                options=sorted(config.STATE_CODES, key=lambda c: config.STATE_CODES[c]),
                format_func=lambda c: config.STATE_CODES[c],
            )

        fetch_year = st.text_input("Year", value=str(date.today().year))
        fetch_year_type = st.selectbox("Year type", ["calendar", "financial"])

        if st.button("Fetch now", type="primary"):
            if fetch_scope != "National only (fast)" and not selected_states:
                st.error("Pick at least one state, or switch scope to National only.")
            else:
                progress_area = st.empty()
                log_lines = []

                def progress(msg: str) -> None:
                    log_lines.append(msg)
                    progress_area.text("\n".join(log_lines[-8:]))

                with st.spinner("Scraping vahan.parivahan.gov.in ..."):
                    df = jobs.run_jobs(
                        states=selected_states or None,
                        year=fetch_year,
                        year_type=fetch_year_type,
                        include_all_state=fetch_scope != "Selected states (RTO-wise)",
                        include_per_state=fetch_scope != "National only (fast)",
                        headless=True,
                        progress_cb=progress,
                    )
                st.success(f"Fetched {len(df)} rows.")
                st.rerun()
        st.divider()

    st.header("Load data snapshot")
    if IS_DEPLOYED:
        st.caption(
            "View-only deployment -- scraping doesn't run here. Fetch data "
            "locally (`python fetch_data.py`), then upload the resulting "
            "data/vahan.db below to refresh what this app shows. Lost on "
            "container restart, so re-upload if the dashboard looks empty "
            "after a period of inactivity."
        )
    else:
        st.caption("Restore a previously saved data/vahan.db snapshot.")
    # file_uploader's value persists across reruns (it's session state), so
    # without this guard "if uploaded is not None: ...; st.rerun()" would
    # re-fire forever -- every rerun sees the same non-None uploaded file
    # and reruns again, never letting the page settle. Track the specific
    # upload we've already processed (Streamlit gives each UploadedFile a
    # stable file_id) and only act on a genuinely new one.
    uploaded_db = st.file_uploader("data/vahan.db", type=["db"], key="db_uploader")
    if uploaded_db is not None and st.session_state.get("_db_upload_id") != uploaded_db.file_id:
        os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
        with open(config.DB_PATH, "wb") as f:
            f.write(uploaded_db.getbuffer())
        st.session_state["_db_upload_id"] = uploaded_db.file_id
        st.success("Snapshot loaded.")
        st.rerun()

    with st.expander("Uttar Pradesh dealer mapping (optional)"):
        st.caption(
            "Also excluded from the repo (business/partner data). Upload "
            "data/up_rto_dealer_mapping.csv here to enable the RTO & "
            "Dealership View and District Growth Map on this instance -- "
            "skip this if you'd rather that data never leaves your machine."
        )
        uploaded_map = st.file_uploader(
            "data/up_rto_dealer_mapping.csv", type=["csv"], key="dealer_map_uploader",
        )
        if uploaded_map is not None and st.session_state.get("_dealer_map_upload_id") != uploaded_map.file_id:
            os.makedirs(os.path.dirname(config.UP_DEALER_MAPPING_PATH), exist_ok=True)
            with open(config.UP_DEALER_MAPPING_PATH, "wb") as f:
                f.write(uploaded_map.getbuffer())
            st.session_state["_dealer_map_upload_id"] = uploaded_map.file_id
            st.success("Dealer mapping loaded.")
            st.rerun()

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
available = storage.available_reports()

if available.empty:
    if IS_DEPLOYED:
        st.info(
            "No data yet. Run `python fetch_data.py` locally, then upload "
            "the resulting **data/vahan.db** using the **Load data "
            "snapshot** uploader in the sidebar."
        )
    else:
        st.info(
            "No data yet. Use **Fetch now** in the sidebar, or run "
            "`python fetch_data.py` from a terminal, to pull data first."
        )
    st.stop()

mm_matcher = growth.exact_matcher("MAHINDRA & MAHINDRA LIMITED")
tractor_matcher = growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS)


def _periods_from_tagged_months(df: pd.DataFrame) -> tuple:
    """Derive (current, prior, yoy) (year, month) tuples from whatever
    month-tagged snapshots are actually present in a 3-snapshot frame like
    jobs.fetch_up_rto_maker_data's output, instead of assuming it's in
    lockstep with a DIFFERENT job's "latest reported month". The per-RTO
    fetch is expensive (~230 fetches) and only refreshed on demand, so it
    routinely lags behind the regular monthly data by a month or more --
    deriving its own reference period from its own data means the RTO/
    Dealership table and district map stay correct (showing whatever
    month they actually have) instead of going blank or crashing whenever
    the two data sources fall out of sync. Returns (None, None, None) if
    no month-tagged rows exist.
    """
    pairs = {
        (int(y), m) for y, m in df[["year", "month"]].drop_duplicates().itertuples(index=False)
        if m
    }
    if not pairs:
        return None, None, None
    ordered = sorted(pairs, key=lambda p: (p[0], config.MONTH_ORDER.index(p[1])))
    cur_yr, cur_mo = ordered[-1]
    current = (str(cur_yr), cur_mo)
    others = ordered[:-1]
    yoy_match = next((p for p in others if p[0] == cur_yr - 1 and p[1] == cur_mo), None)
    yoy = (str(yoy_match[0]), yoy_match[1]) if yoy_match else None
    remaining = [p for p in others if p != yoy_match]
    prior = (str(remaining[-1][0]), remaining[-1][1]) if remaining else None
    return current, prior, yoy


# Redesigned dashboard: one Segment/Scope/Fuel choice at a time (not "show
# every combination stacked on the page", the old design) drives one
# comprehensive monthly table plus (Uttar Pradesh only) one comprehensive
# RTO/Dealership table and the district map -- see README's "Dashboard
# layout" section for the full rationale.
filter_cols = st.columns(3)
segment_choice = filter_cols[0].radio(
    "Segment", list(config.SEGMENTS.keys()), horizontal=True,
)
seg_def = config.SEGMENTS[segment_choice]

# config.PINNED_SCOPES is the sole source of truth for which scopes have
# meaningful RTO/dealership-level data behind them (currently just Uttar
# Pradesh) -- the State dropdown is built from it rather than
# config.STATE_CODES so it never offers a state with no dealer mapping.
_STATE_SCOPES = {label: (scope, code) for label, scope, code in config.PINNED_SCOPES if scope == "STATE"}
_ALL_INDIA_SCOPE = next((scope, code) for label, scope, code in config.PINNED_SCOPES if scope == "ALL")

scope_choice = filter_cols[1].radio("Scope", ["All India", "State"], horizontal=True)
if scope_choice == "State":
    scope_label = filter_cols[1].selectbox("State", list(_STATE_SCOPES.keys()))
    scope, state_code = _STATE_SCOPES[scope_label]
else:
    scope_label = "All India"
    scope, state_code = _ALL_INDIA_SCOPE

fuel_choice = filter_cols[2].selectbox("Fuel", ["All"] + list(config.FUEL_GROUPS.keys()))
fuel_filter_value = "" if fuel_choice == "All" else fuel_choice

title_suffix = f" — {segment_choice}" + ("" if fuel_choice == "All" else f" — {fuel_choice}")
st.markdown(f"## {scope_label}{title_suffix}")

# -----------------------------------------------------------------
# Monthly TIV / M&M / Market Share table -- the dashboard's main view.
# Y=Maker X=Month Wise, filtered to this Segment via the VhCatg checkbox
# (see jobs.SEGMENT_MAKER_MONTH_JOBS) and, if a specific Fuel was picked,
# also filtered via the Fuel checkbox panel (see
# jobs.fetch_fuel_scoped_month_data -- a separate, optional fetch, since
# fetching every fuel group up front would multiply the regular refresh
# time considerably; "Fuel = All" needs none of that and is always
# available from the regular fetch).
# -----------------------------------------------------------------
month_df = storage.load_records(
    scope=scope, state_code=state_code, y_axis="Maker", x_axis="Month Wise",
    vehicle_category=seg_def["col_code"], month="", rto="",
    fuel_filter=fuel_filter_value,
)

# The "latest reported month" driving MoM/YoY everywhere on this page
# (including the RTO/Dealership table and district map below, which have
# their own independent data source) is deliberately read from Vehicle
# Category x Month Wise -- a job that's always part of the regular fetch
# for every scope, regardless of whether this particular Segment/Fuel
# combo's Maker x Month Wise data has been fetched yet. Deriving it from
# month_df instead would make the RTO/Dealership section (which doesn't
# depend on month_df at all) go blank too just because one Fuel filter
# combination hasn't been fetched -- a real bug caught by testing the
# State/Uttar Pradesh scope with "Fuel" left on a not-yet-fetched value.
_period_seg_df = storage.load_records(
    scope=scope, state_code=state_code, y_axis="Vehicle Category", x_axis="Month Wise",
)
current_period = prior_period = yoy_period = None
latest_year = latest_month = None
_overall_g = growth.growth_for(_period_seg_df, growth.exact_matcher(seg_def["row_label"]))
if _overall_g:
    latest_year, latest_month = _overall_g["latest_year"], _overall_g["latest_month"]
    current_period = (str(latest_year), latest_month)
    prior_period = growth.prior_month(*current_period)
    yoy_period = (str(int(latest_year) - 1), latest_month)

if month_df.empty:
    if fuel_choice != "All":
        st.info(
            f"No {fuel_choice}-filtered monthly data yet for {scope_label} / "
            f"{segment_choice}. This is a separate, optional fetch -- run "
            "`jobs.fetch_fuel_scoped_month_data` for this scope to enable it "
            "(see README)."
        )
    else:
        st.info(f"No data for {scope_label} / {segment_choice} yet. Fetch it from the sidebar.")
else:
    month_table = growth.segment_month_table(month_df, mm_matcher, exclude_matcher=tractor_matcher)
    if month_table.empty:
        st.caption("Not enough data (need two years fetched) to build this table yet.")
    else:
        years_present = sorted(month_df["year"].astype(int).unique())
        prior_yr, latest_yr = years_present[-2], years_present[-1]
        st.dataframe(
            style_growth(month_table, [
                "MoM Vol Growth", "MoM MS Growth", "YoY Vol Growth", "YoY MS Growth",
            ]),
            width="stretch", hide_index=True,
            column_config={
                f"{prior_yr} TIV": st.column_config.NumberColumn(format="%d"),
                f"{prior_yr} M&M": st.column_config.NumberColumn(format="%d"),
                f"{prior_yr} Market Share": st.column_config.NumberColumn(format="%.2f%%"),
                f"{latest_yr} TIV": st.column_config.NumberColumn(format="%d"),
                f"{latest_yr} M&M": st.column_config.NumberColumn(format="%d"),
                f"{latest_yr} Market Share": st.column_config.NumberColumn(format="%.2f%%"),
                "MoM Vol Growth": st.column_config.NumberColumn(format="%+.1f%%"),
                "MoM MS Growth": st.column_config.NumberColumn(format="%+.2f"),
                "YoY Vol Growth": st.column_config.NumberColumn(format="%+.1f%%"),
                "YoY MS Growth": st.column_config.NumberColumn(format="%+.2f"),
            },
            key=f"{scope_label}_{segment_choice}_{fuel_choice}_month_table",
        )
        st.caption(
            f"TIV = every maker's registrations that month within the "
            f"{segment_choice} segment"
            + ("" if fuel_choice == "All" else f" and {fuel_choice} fuel group")
            + " (tractor/farm-equipment entities excluded from both TIV and "
            "M&M -- config.TRACTOR_EXCLUDE_KEYWORDS -- since those show up "
            "even under the Personal/LMV vehicle-category filter and aren't "
            "really part of the passenger/commercial market this table "
            "represents). M&M = Mahindra & Mahindra Limited's registrations "
            "only (its tractor-division entities excluded the same way, "
            "exact-matched on the passenger/commercial entity name). Market "
            "Share = M&M / TIV. MoM "
            "compares each month against the one before it (December of "
            f"{prior_yr} for January); YoY compares the same calendar month "
            f"a year apart. The Total row is a year-to-date sum for "
            f"{latest_yr} -- its YoY figure compares a partial year against "
            f"{prior_yr}'s complete one and will understate growth (or show "
            "false degrowth) for that reason alone, not a real trend."
        )

# -----------------------------------------------------------------
# RTO & Dealership View + District Growth Map: Uttar Pradesh only, since
# the organization's RTO -> Sub-State / District / Dealership territory
# mapping (config.UP_DEALER_MAPPING_PATH) has only been filled in for UP's
# 76 RTOs so far.
# -----------------------------------------------------------------
if state_code == "UP":
    dealer_map = dealer_mapping.load_dealer_mapping()
    if dealer_map is None:
        # Same "lost on container restart" issue as data/vahan.db (see the
        # sidebar uploader), but for this second file -- without this
        # caption, this whole section just silently doesn't appear after a
        # redeploy, which reads as "the feature is gone" rather than
        # "re-upload the CSV in the sidebar."
        st.markdown("**RTO & Dealership View / District Growth Map**")
        st.caption(
            "Uttar Pradesh dealer mapping not loaded -- upload "
            "data/up_rto_dealer_mapping.csv in the sidebar (\"Load data "
            "snapshot\" -> \"Uttar Pradesh dealer mapping\") to show this "
            "section. Lost on container restart just like data/vahan.db, "
            "so this needs a separate re-upload after every redeploy."
        )
    else:
        rto_maker_df = storage.load_records(
            scope=scope, state_code=state_code, y_axis="Maker", x_axis="Vehicle Category",
        )
        rto_maker_df = rto_maker_df[rto_maker_df["rto"] != ""]
        rto_current_period, rto_prior_period, rto_yoy_period = _periods_from_tagged_months(rto_maker_df)

        st.markdown("**RTO & Dealership View**")
        picker_cols = st.columns(2)
        sub_state_choice = picker_cols[0].radio(
            "Sub-state", ["All"] + dealer_mapping.SUB_STATES, horizontal=True,
        )
        report_by = picker_cols[1].radio("Report by", ["RTO", "Dealership"], horizontal=True)

        if rto_maker_df.empty or rto_current_period is None:
            st.caption("No per-RTO maker data yet -- run jobs.fetch_up_rto_maker_data.")
        else:
            sub_state_filter = None if sub_state_choice == "All" else sub_state_choice
            if report_by == "RTO":
                table2 = dealer_mapping.rto_level_rollup(
                    rto_maker_df, dealer_map, mm_matcher, seg_def["col_code"],
                    rto_current_period, rto_prior_period, rto_yoy_period, sub_state=sub_state_filter,
                )
                entity_col = "RTO"
            else:
                table2 = dealer_mapping.dealership_maker_rollup(
                    rto_maker_df, dealer_map, mm_matcher, seg_def["col_code"],
                    rto_current_period, rto_prior_period, rto_yoy_period, sub_state=sub_state_filter,
                )
                entity_col = "Dealership"

            entity_options = ["All"] + (
                sorted(table2[entity_col].dropna().unique()) if not table2.empty else []
            )
            entity_choice = st.selectbox(entity_col, entity_options)
            if entity_choice != "All":
                table2 = table2[table2[entity_col] == entity_choice]

            display_table = table2.rename(columns={
                "Total Volume": "TIV",
                "Maker Volume": "M&M",
                "Market share %": "Market Share",
                "Maker MoM %": "MoM Vol Growth",
                "Maker YoY %": "YoY Vol Growth",
                "Share MoM (pts)": "MoM MS Growth",
                "Share YoY (pts)": "YoY MS Growth",
            })
            extra_col = "Matching Dealership" if entity_col == "RTO" else "RTOs"
            display_table = display_table[[
                entity_col, extra_col, "TIV", "M&M", "Market Share",
                "MoM Vol Growth", "MoM MS Growth", "YoY Vol Growth", "YoY MS Growth",
            ]].sort_values("Market Share", ascending=False)

            st.dataframe(
                style_growth(display_table, [
                    "MoM Vol Growth", "MoM MS Growth", "YoY Vol Growth", "YoY MS Growth",
                ]),
                width="stretch", hide_index=True,
                column_config={
                    "TIV": st.column_config.NumberColumn(format="%d"),
                    "M&M": st.column_config.NumberColumn(format="%d"),
                    "Market Share": st.column_config.NumberColumn(format="%.2f%%"),
                    "MoM Vol Growth": st.column_config.NumberColumn(format="%+.1f%%"),
                    "MoM MS Growth": st.column_config.NumberColumn(format="%+.2f"),
                    "YoY Vol Growth": st.column_config.NumberColumn(format="%+.1f%%"),
                    "YoY MS Growth": st.column_config.NumberColumn(format="%+.2f"),
                },
                key=f"{scope_label}_{segment_choice}_{report_by}_rto_dealer_table",
            )
            current_label = f"{rto_current_period[1].title()} {rto_current_period[0]}"
            prior_label = f"{rto_prior_period[1].title()} {rto_prior_period[0]}"
            yoy_label = f"{rto_yoy_period[1].title()} {rto_yoy_period[0]}"
            st.caption(
                f"TIV = all makers' registrations in {current_label} within "
                f"the {segment_choice} segment (tractors included -- no "
                "exclusion here, unlike the M&M figure). Market Share = "
                "M&M / TIV, within that RTO (or dealership's RTOs combined) "
                f"only. MoM/YoY compare {current_label} against {prior_label} "
                f"and {yoy_label} respectively -- true single-month "
                "snapshots via Vahan's RTO filter + month drill-down (see "
                "jobs.fetch_up_rto_maker_data), not YTD-vs-full-year "
                "comparisons. \"(no dealership assigned)\" covers RTOs with "
                "no dealership on file (mostly Western UP)."
            )

        # ---------------------------------------------------------
        # District growth map: YoY registrations for the selected segment,
        # summed across all makers, rolled up from RTO to district.
        # ---------------------------------------------------------
        st.markdown("**District Growth Map**")
        geojson = up_map.load_up_geojson()
        if geojson is None:
            st.caption(f"No district boundary file at {up_map.GEOJSON_PATH}.")
        elif rto_maker_df.empty or rto_current_period is None:
            st.caption("No per-RTO maker data yet -- run jobs.fetch_up_rto_maker_data.")
        else:
            district_growth = up_map.compute_district_growth(
                rto_maker_df, dealer_map, [seg_def["col_code"]], rto_current_period, rto_yoy_period,
            )
            active_districts = (
                None if sub_state_choice == "All"
                else set(district_growth.loc[
                    district_growth["sub_state"] == sub_state_choice, "district"
                ])
            )
            fig, unresolved = up_map.build_growth_choropleth(
                district_growth, geojson,
                title=f"{rto_current_period[1].title()} {rto_current_period[0]} vs "
                      f"{rto_yoy_period[1].title()} {rto_yoy_period[0]} — "
                      f"district-wise registration growth ({segment_choice})"
                      + ("" if sub_state_choice == "All" else f", {sub_state_choice} highlighted"),
                active_districts=active_districts,
            )
            if fig is None:
                st.caption("No districts with both a boundary match and prior-year data to compare.")
            else:
                st.plotly_chart(fig, width="stretch", key=f"{scope_label}_{segment_choice}_district_map")
            if unresolved:
                with st.expander(f"{len(unresolved)} district(s) not found in the boundary file"):
                    st.write(", ".join(unresolved))
            st.caption(
                f"YoY growth in {segment_choice} registrations for "
                f"{rto_current_period[1].title()} {rto_current_period[0]}, summed "
                "across all makers, aggregated from RTO to district via "
                "config.UP_DEALER_MAPPING_PATH. District boundaries: "
                "udit-001/india-maps-data (public GeoJSON, not from Vahan)."
            )

st.divider()
st.subheader("Stored reports")
st.dataframe(available, width="stretch", hide_index=True)
