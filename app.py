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

st.subheader("Segment")
segment_choice = st.radio(
    "Show data for", ["All"] + list(config.SEGMENTS.keys()),
    horizontal=True,
)
active_segments = (
    config.SEGMENTS if segment_choice == "All"
    else {segment_choice: config.SEGMENTS[segment_choice]}
)


def render_scope(scope_label: str, scope: str, state_code: str) -> None:
    seg_df = storage.load_records(
        scope=scope, state_code=state_code,
        y_axis="Vehicle Category", x_axis="Month Wise",
    )
    maker_seg_df = storage.load_records(
        scope=scope, state_code=state_code,
        y_axis="Maker", x_axis="Vehicle Category", month="", rto="",
    )
    # Current + prior month drill-down snapshots (see jobs.fetch_mom_data /
    # scraper.set_month_drilldown) -- lets M&M market share and the Maker
    # Watchlist show true MoM growth, unlike the YTD-labeled annual figures
    # above which have no month dimension of their own.
    maker_seg_mom_df = storage.load_records(
        scope=scope, state_code=state_code,
        y_axis="Maker", x_axis="Vehicle Category", rto="",
    )
    maker_seg_mom_df = maker_seg_mom_df[maker_seg_mom_df["month"] != ""]

    st.markdown(f"## {scope_label}")

    if seg_df.empty and maker_seg_df.empty:
        st.info(f"No data for {scope_label} yet. Fetch it from the sidebar.")
        return

    # The annual jobs (Vehicle Category x Fuel, Maker x Vehicle Category,
    # Maker x Fuel) have no month dimension, so Vahan gives whatever total
    # exists for a year -- the FULL 12 months for a completed year, but
    # only however many months have happened so far for the current year.
    # Comparing those two totals as if both were full years is wrong (a
    # 7-month total will always look like "degrowth" against a 12-month
    # total, regardless of the real trend) -- see growth.py's docstring.
    # This derives the real cutoff month from the monthly data so every
    # annual figure below can be labeled "(YTD thru <month>)" instead of
    # silently implying a full year.
    overall_g = growth.growth_for(seg_df, lambda _row: True) if not seg_df.empty else None
    overall_latest_year = overall_g["latest_year"] if overall_g else None
    overall_latest_month = overall_g["latest_month"] if overall_g else None

    def ytd_label(year) -> str:
        if overall_latest_year is not None and str(year) == str(overall_latest_year):
            return f"{year} (YTD thru {overall_latest_month.title()})"
        return str(year)

    # (year, month) pair to treat as "current" / "prior" for every MoM
    # market-share figure below, so they all agree on the same reporting
    # month rather than each drill-down job silently picking its own latest
    # snapshot. Tied to the same latest month as the YTD label above.
    current_period = prior_period = None
    if overall_latest_year is not None:
        current_period = (str(overall_latest_year), overall_latest_month)
        prior_period = growth.prior_month(*current_period)

    # -----------------------------------------------------------------
    # Segment Overview: Personal (LMV) vs Commercial (LGV)
    # -----------------------------------------------------------------
    st.markdown("**Segment Overview**")
    if seg_df.empty:
        st.caption("No segment monthly data yet.")
    else:
        seg_cols = st.columns(len(active_segments))
        trend_by_segment: dict[str, list[dict]] = {}
        for col, (seg_name, seg_def) in zip(seg_cols, active_segments.items()):
            g = growth.growth_for(seg_df, growth.exact_matcher(seg_def["row_label"]))
            with col, st.container(border=True):
                st.markdown(f"**{seg_name}** ({seg_def['row_label'].title()})")
                if g is None:
                    st.caption("No data")
                    continue
                mm_share = growth.annual_segment_share(
                    maker_seg_df, growth.exact_matcher("MAHINDRA & MAHINDRA LIMITED"),
                    seg_def["col_code"],
                    exclude_matcher=growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS),
                )
                mm_mom = None
                if current_period and prior_period and not maker_seg_mom_df.empty:
                    mm_mom = growth.mom_segment_share(
                        maker_seg_mom_df, growth.exact_matcher("MAHINDRA & MAHINDRA LIMITED"),
                        seg_def["col_code"], current_period, prior_period,
                        exclude_matcher=growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS),
                    )
                row1 = st.columns(2)
                with row1[0]:
                    st.metric(
                        f"{g['latest_month']} {g['latest_year']}",
                        f"{g['latest_value']:,.0f}",
                        delta=None if g["mom_pct"] is None else f"{g['mom_pct']:+.1f}% MoM",
                    )
                with row1[1]:
                    if mm_share and mm_share["share_pct"] is not None:
                        st.metric(
                            f"M&M market share ({ytd_label(mm_share['year'])})",
                            f"{mm_share['share_pct']:.2f}%",
                            delta=None if not mm_mom or mm_mom["mom_pts"] is None
                                  else f"{mm_mom['mom_pts']:+.2f} pts MoM",
                            help="MoM compares this month's share against "
                                 "last month's, both drilled down from the "
                                 "same annual job via Vahan's month "
                                 "drill-down selector (not a Month Wise "
                                 "axis, which this job doesn't have). See "
                                 "YoY to the right for the full-period "
                                 "comparison; if the current year is still "
                                 "in progress, that one is YTD vs. the "
                                 "prior *full* year -- watch for seasonal "
                                 "skew there.",
                        )
                    else:
                        st.metric("M&M market share", "—")
                row2 = st.columns(2)
                with row2[0]:
                    st.metric(
                        f"vs {g['latest_month']} {g['yoy_year']}",
                        f"{g['yoy_value']:,.0f}" if g["yoy_value"] is not None else "—",
                        delta=None if g["yoy_pct"] is None else f"{g['yoy_pct']:+.1f}% YoY",
                    )
                with row2[1]:
                    if mm_share and mm_share["prior_share_pct"] is not None:
                        st.metric(
                            f"vs {mm_share['prior_year']} market share",
                            f"{mm_share['prior_share_pct']:.2f}%",
                            delta=None if mm_share["yoy_pts"] is None
                                  else f"{mm_share['yoy_pts']:+.2f} pts YoY",
                        )
                    else:
                        st.metric("vs prior year market share", "—")
                seg_frames = trend_by_segment.setdefault(seg_name, [])
                for yr, series in g["series_by_year"].items():
                    for month in config.MONTH_ORDER:
                        if month in series:
                            seg_frames.append(
                                {"Year": yr, "Month": month, "Count": series[month]}
                            )

        # One trend chart per segment, side by side -- each with just its
        # own current/prior year lines, not mixed with the other segment's.
        if trend_by_segment:
            trend_cols = st.columns(len(active_segments))
            for col, seg_name in zip(trend_cols, active_segments):
                seg_frames = trend_by_segment.get(seg_name)
                if not seg_frames:
                    continue
                seg_trend_df = pd.DataFrame(seg_frames)
                seg_trend_df["Month"] = pd.Categorical(
                    seg_trend_df["Month"], categories=config.MONTH_ORDER, ordered=True
                )
                with col:
                    fig = px.line(
                        seg_trend_df.sort_values("Month"), x="Month", y="Count", color="Year",
                        markers=True, title=f"{scope_label} — {seg_name} monthly trend",
                    )
                    st.plotly_chart(fig, width="stretch", key=f"{scope_label}_{seg_name}_trend")

    # -----------------------------------------------------------------
    # Maker Watchlist: always scoped to the selected segment(s) -- a
    # maker's market share *within* Personal or *within* Commercial, never
    # a mixed total across all vehicle categories. This is annual (not
    # monthly) since the site has no single pivot combining maker, segment
    # and month together.
    # -----------------------------------------------------------------
    st.markdown("**Maker Watchlist**")
    if maker_seg_df.empty:
        st.caption("No maker x vehicle-category data yet.")
    else:
        latest_year = maker_seg_df["year"].astype(int).max()
        year_df = maker_seg_df[maker_seg_df["year"].astype(int) == latest_year]
        tractor_matcher = growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS)
        excluded_entities = sorted(
            year_df.loc[year_df["row_label"].apply(tractor_matcher), "row_label"].unique()
        )
        year_df = year_df[~year_df["row_label"].apply(tractor_matcher)]

        for seg_name, seg_def in active_segments.items():
            container = st.container(border=True)
            container.markdown(
                f"**{seg_name}** ({seg_def['row_label'].title()}) -- {ytd_label(latest_year)}"
            )
            total_market = year_df.loc[
                year_df["col_label"].str.upper() == seg_def["col_code"], "value"
            ].sum()
            maker_source = (
                config.COMMERCIAL_MAKER_WATCHLIST if seg_name == "Commercial"
                else config.PERSONAL_MAKER_WATCHLIST
            )

            rows = []
            for maker_name, exact_name in maker_source.items():
                matcher = growth.exact_matcher(exact_name)
                matched_rows = year_df[year_df["row_label"].apply(matcher)]
                matched = sorted(matched_rows["row_label"].unique())
                maker_value = matched_rows.loc[
                    matched_rows["col_label"].str.upper() == seg_def["col_code"], "value"
                ].sum()
                share = (maker_value / total_market * 100) if total_market else None
                mom_pts = None
                if current_period and prior_period and not maker_seg_mom_df.empty:
                    maker_mom = growth.mom_segment_share(
                        maker_seg_mom_df, matcher, seg_def["col_code"],
                        current_period, prior_period,
                        exclude_matcher=tractor_matcher,
                    )
                    if maker_mom:
                        mom_pts = maker_mom["mom_pts"]
                rows.append({
                    "Maker": maker_name,
                    "Registrations": maker_value,
                    "Market share %": round(share, 2) if share is not None else None,
                    "MoM (pts)": round(mom_pts, 2) if mom_pts is not None else None,
                    "Matched Vahan entities": ", ".join(matched) if matched else "(none found)",
                })
            seg_table = pd.DataFrame(rows).sort_values("Market share %", ascending=False)
            container.dataframe(
                style_growth(seg_table, ["MoM (pts)"]), width="stretch", hide_index=True,
                column_config={
                    "Registrations": st.column_config.NumberColumn(format="%d"),
                    "Market share %": st.column_config.NumberColumn(format="%.2f%%"),
                    "MoM (pts)": st.column_config.NumberColumn(format="%+.2f"),
                },
                key=f"{scope_label}_{seg_name}_maker_table",
            )
        current_label = f"{current_period[1].title()} {current_period[0]}" if current_period else "this month"
        prior_label = f"{prior_period[1].title()} {prior_period[0]}" if prior_period else "last month"
        st.caption(
            "Market share = a maker's registrations in this segment / "
            "*all* makers' registrations in this segment, for this scope "
            "and year (tractor/farm-equipment entities excluded from both, "
            "see below). Each segment shows a fixed, exact-match list of "
            "makers -- config.PERSONAL_MAKER_WATCHLIST and "
            "config.COMMERCIAL_MAKER_WATCHLIST -- edit either dict to "
            "add/remove makers or fix a mismatch. MoM (pts) compares the "
            f"maker's share in {current_label} against {prior_label}, both "
            "drilled down from this same annual job via Vahan's month "
            "drill-down selector (see growth.mom_segment_share) -- blank "
            "if that drill-down wasn't fetched for this scope."
        )
        if excluded_entities:
            with st.expander(
                f"{len(excluded_entities)} tractor/farm-equipment entities "
                "excluded from this scope's totals"
            ):
                st.write(", ".join(excluded_entities))

    # -----------------------------------------------------------------
    # Fuel Overview: always scoped to the selected segment(s), same as
    # Maker Watchlist -- never a total spanning all vehicle types. Uses
    # the annual Vehicle Category x Fuel breakdown for the YTD volume/YoY
    # share columns (no month dimension of its own), plus a month
    # drill-down snapshot pair (seg_fuel_mom_df) for true MoM share.
    # -----------------------------------------------------------------
    seg_fuel_df = storage.load_records(
        scope=scope, state_code=state_code, y_axis="Vehicle Category", x_axis="Fuel",
        month="",
    )
    seg_fuel_mom_df = storage.load_records(
        scope=scope, state_code=state_code, y_axis="Vehicle Category", x_axis="Fuel",
    )
    seg_fuel_mom_df = seg_fuel_mom_df[seg_fuel_mom_df["month"] != ""]
    st.markdown("**Fuel Overview**")
    if seg_fuel_df.empty:
        st.caption("No segment x fuel data yet.")
    else:
        fuel_matchers = {
            fuel_name: growth.exact_set_matcher(values)
            for fuel_name, values in config.FUEL_GROUPS.items()
        }
        for seg_name, seg_def in active_segments.items():
            row_matcher = growth.exact_matcher(seg_def["row_label"])
            container = st.container(border=True)
            container.markdown(f"**{seg_name}** ({seg_def['row_label'].title()})")
            rows = []
            for fuel_name, matcher in fuel_matchers.items():
                gs = growth.annual_group_share(seg_fuel_df, row_matcher, matcher)
                if gs is None:
                    continue
                mom_pts = None
                if current_period and prior_period and not seg_fuel_mom_df.empty:
                    fuel_mom = growth.mom_group_share(
                        seg_fuel_mom_df, row_matcher, matcher, current_period, prior_period,
                    )
                    if fuel_mom:
                        mom_pts = fuel_mom["mom_pts"]
                rows.append({
                    "Fuel": fuel_name,
                    "Period": ytd_label(gs["year"]),
                    "Volume": gs["value"],
                    "Market share %": round(gs["share_pct"], 2) if gs["share_pct"] is not None else None,
                    "Share MoM (pts)": round(mom_pts, 2) if mom_pts is not None else None,
                    "Share YoY (pts)": round(gs["yoy_share_pts"], 2) if gs["yoy_share_pts"] is not None else None,
                })
            fuel_table = pd.DataFrame(rows).sort_values("Market share %", ascending=False)
            container.dataframe(
                style_growth(fuel_table, ["Share MoM (pts)", "Share YoY (pts)"]),
                width="stretch", hide_index=True,
                column_config={
                    "Volume": st.column_config.NumberColumn(format="%d"),
                    "Market share %": st.column_config.NumberColumn(format="%.2f%%"),
                    "Share MoM (pts)": st.column_config.NumberColumn(format="%+.2f"),
                    "Share YoY (pts)": st.column_config.NumberColumn(format="%+.2f"),
                },
                key=f"{scope_label}_{seg_name}_fuel_table",
            )
        st.caption(
            "Market share = this fuel group's registrations within this "
            "segment / *all* fuel groups' registrations within this "
            "segment, for the given period. Share MoM (pts) compares this "
            "month's share against last month's, both drilled down to a "
            "single month via Vahan's month drill-down selector (see "
            "growth.mom_group_share) -- blank if that drill-down wasn't "
            "fetched for this scope. There's no volume YoY % column here "
            "on purpose: the annual job behind Volume/Market share %/Share "
            "YoY has no month dimension, so a still-in-progress year's "
            "total (\"YTD thru <month>\") isn't comparable to the prior "
            "*full* year's total -- that comparison would always look like "
            "degrowth regardless of the real trend, since it's really "
            "comparing e.g. 7 months of registrations against 12. Share "
            "YoY (pts) is less distorted by this (both years' shares are "
            "computed the same way, within their own period) but can "
            "still carry some seasonal skew if a fuel's popularity swings "
            "across the months the current year hasn't reached yet. "
            "Groups are exact, non-overlapping sets of Vahan's raw fuel "
            "values (config.FUEL_GROUPS) -- edit that dict to move a value "
            "between groups."
        )

    # -----------------------------------------------------------------
    # Fuel-wise Maker Watchlist: one heatmap per segment, using Maker x Fuel
    # PRE-FILTERED to that segment's vehicle category (LMV/LGV) via the
    # VhCatg checkbox panel (see scraper.set_vehicle_category_filter) --
    # not the old all-vehicle-types aggregate. That means "market share"
    # here is a maker's registrations in this fuel *within this segment* /
    # all makers' registrations in this fuel *within this segment*, so it
    # sums close to 100% across a segment's own watchlist makers (the
    # remaining gap is non-tractor makers in that segment who aren't on
    # either watchlist -- see the expander below for exact totals). Annual
    # only (Maker x Fuel has no month dimension), tractor entities excluded
    # from both numerator and denominator, same as the segment Maker
    # Watchlist.
    # -----------------------------------------------------------------
    st.markdown("**Fuel-wise Maker Watchlist**")
    fuel_matchers = {
        fuel_name: growth.exact_set_matcher(values)
        for fuel_name, values in config.FUEL_GROUPS.items()
    }
    mf_tractor_matcher = growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS)

    for seg_name, seg_def in active_segments.items():
        container = st.container(border=True)
        container.markdown(f"**{seg_name}** ({seg_def['row_label'].title()})")
        maker_fuel_df = storage.load_records(
            scope=scope, state_code=state_code, y_axis="Maker", x_axis="Fuel",
            vehicle_category=seg_def["col_code"], month="",
        )
        maker_fuel_mom_df = storage.load_records(
            scope=scope, state_code=state_code, y_axis="Maker", x_axis="Fuel",
            vehicle_category=seg_def["col_code"],
        )
        maker_fuel_mom_df = maker_fuel_mom_df[maker_fuel_mom_df["month"] != ""]
        if maker_fuel_df.empty:
            container.caption("No maker x fuel data yet for this segment.")
            continue

        mf_latest_year = maker_fuel_df["year"].astype(int).max()
        mf_year_df = maker_fuel_df[maker_fuel_df["year"].astype(int) == mf_latest_year]
        mf_excluded = sorted(
            mf_year_df.loc[mf_year_df["row_label"].apply(mf_tractor_matcher), "row_label"].unique()
        )
        mf_year_df = mf_year_df[~mf_year_df["row_label"].apply(mf_tractor_matcher)]

        totals_by_fuel = {
            fuel_name: mf_year_df.loc[mf_year_df["col_label"].apply(matcher), "value"].sum()
            for fuel_name, matcher in fuel_matchers.items()
        }

        maker_source = (
            config.COMMERCIAL_MAKER_WATCHLIST if seg_name == "Commercial"
            else config.PERSONAL_MAKER_WATCHLIST
        )

        mf_rows = []
        for maker_name, exact_name in maker_source.items():
            maker_matcher = growth.exact_matcher(exact_name)
            matched_rows = mf_year_df[mf_year_df["row_label"].apply(maker_matcher)]
            row = {"Maker": maker_name}
            for fuel_name, matcher in fuel_matchers.items():
                value = matched_rows.loc[matched_rows["col_label"].apply(matcher), "value"].sum()
                total = totals_by_fuel[fuel_name]
                share = (value / total * 100) if total else None
                row[f"{fuel_name} Vol"] = value
                row[f"{fuel_name} Share %"] = round(share, 2) if share is not None else None
                mom_pts = None
                if current_period and prior_period and not maker_fuel_mom_df.empty:
                    fuel_maker_mom = growth.mom_maker_group_share(
                        maker_fuel_mom_df, maker_matcher, matcher, current_period, prior_period,
                        exclude_matcher=mf_tractor_matcher,
                    )
                    if fuel_maker_mom:
                        mom_pts = fuel_maker_mom["mom_pts"]
                row[f"{fuel_name} MoM (pts)"] = round(mom_pts, 2) if mom_pts is not None else None
            mf_rows.append(row)

        maker_fuel_table = pd.DataFrame(mf_rows)

        # Compare magnitude across a grid -> heatmap, one sequential hue.
        # Sort makers by combined share across shown fuel groups so the
        # darkest cells cluster near the top instead of being scattered.
        heatmap_df = maker_fuel_table.set_index("Maker")[
            [f"{f} Share %" for f in config.FUEL_GROUPS]
        ].fillna(0)
        heatmap_df.columns = list(config.FUEL_GROUPS.keys())
        heatmap_df = heatmap_df.loc[heatmap_df.sum(axis=1).sort_values(ascending=False).index]
        fig = px.imshow(
            heatmap_df, text_auto=".1f", color_continuous_scale="Blues",
            aspect="auto", labels=dict(color="Market share %"),
            title=f"{seg_name}: market share % by maker x fuel group ({ytd_label(mf_latest_year)})",
        )
        # On a narrow (mobile) viewport there isn't room for all 7 fuel
        # labels -- Plotly's default auto-thinning then silently hides every
        # other x-axis label, which looks like columns went missing (they're
        # still there, just unlabeled). tickmode="array" with an explicit
        # tickvals/ticktext for every column forces all 7 to render
        # regardless of available width (rotated via tickangle so they don't
        # overlap). A horizontal colorbar was tried as an alternative fix but
        # reliably crashed Plotly's internal axis-scaling step at narrow
        # widths ("Something went wrong with axis scaling"), rendering the
        # whole chart as 0x0 -- silently worse than the label-thinning it was
        # meant to fix. Keeping the default (vertical, right-side) colorbar
        # sidesteps that bug entirely.
        # Explicit margins, not automargin -- automargin didn't reliably
        # widen the left margin for the maker-name (y-axis) labels in
        # testing, silently clipping them off-screen. 110px on the left
        # comfortably fits the longest watchlist maker name at this font
        # size; adjust here if a much longer maker name is ever added.
        fig.update_layout(
            height=max(320, 28 * len(heatmap_df) + 140),
            margin=dict(l=110, r=50, t=90, b=110),
        )
        fig.update_xaxes(
            tickangle=90, tickfont=dict(size=10),
            tickmode="array",
            tickvals=list(range(len(heatmap_df.columns))),
            ticktext=list(heatmap_df.columns),
        )
        # Only the x-axis gets a tickfont override -- doing the same on the
        # y-axis (a reversed-order category axis here) reliably crashes
        # Plotly's internal axis-scaling step ("Something went wrong with
        # axis scaling"), which silently renders the whole chart as 0x0
        # instead of throwing where anyone would see it. Confirmed by
        # bisecting each update_layout/update_xaxes/update_yaxes call in
        # isolation. Default y tick font is legible enough given the 110px
        # left margin already reserved for maker names.
        container.plotly_chart(fig, width="stretch", key=f"{scope_label}_{seg_name}_fuel_maker_heatmap")

        with container.expander("Exact numbers (registrations + share per fuel group)"):
            mf_col_config = {}
            for fuel_name in config.FUEL_GROUPS:
                mf_col_config[f"{fuel_name} Vol"] = st.column_config.NumberColumn(format="%d")
                mf_col_config[f"{fuel_name} Share %"] = st.column_config.NumberColumn(format="%.2f%%")
                mf_col_config[f"{fuel_name} MoM (pts)"] = st.column_config.NumberColumn(format="%+.2f")
            mom_cols = [f"{fuel_name} MoM (pts)" for fuel_name in config.FUEL_GROUPS]
            st.dataframe(
                style_growth(maker_fuel_table, mom_cols), width="stretch", hide_index=True,
                column_config=mf_col_config,
                key=f"{scope_label}_{seg_name}_fuel_maker_table",
            )
        if mf_excluded:
            with container.expander(
                f"{len(mf_excluded)} tractor/farm-equipment entities excluded from this segment's totals"
            ):
                st.write(", ".join(mf_excluded))
        container.caption(
            f"{ytd_label(mf_latest_year)} registrations and market share by "
            f"maker within each fuel group, among {seg_name} ({seg_def['col_code']}) "
            "registrations only -- tractor/farm-equipment entities excluded "
            "from both. Shares sum close to 100% per fuel column; the "
            "remainder is other makers in this segment not on "
            f"config.{'COMMERCIAL' if seg_name == 'Commercial' else 'PERSONAL'}_MAKER_WATCHLIST. "
            "MoM (pts) in the exact-numbers table compares this month's "
            "share of the fuel group's total against last month's, both "
            "drilled down to a single month via Vahan's month drill-down "
            "selector (see growth.mom_maker_group_share) -- blank if that "
            "drill-down wasn't fetched for this scope."
        )

    # -----------------------------------------------------------------
    # RTO & Dealership View: Uttar Pradesh only, since the organization's
    # RTO -> Sub-State / District / Dealership territory mapping
    # (config.UP_DEALER_MAPPING_PATH) has only been filled in for UP's 76
    # RTOs so far. Uses the same Rto x Vehicle Category data as any future
    # RTO-wise breakdown -- no maker dimension here, so (like Segment
    # Overview) this can't exclude tractors from the LMV totals.
    # -----------------------------------------------------------------
    dealer_map = dealer_mapping.load_dealer_mapping() if state_code == "UP" else None
    if dealer_map is None and state_code == "UP":
        # Same "lost on container restart" issue as data/vahan.db (see the
        # sidebar uploader), but for this second file -- without this
        # caption, the RTO & Dealership View and District Growth Map
        # sections just silently don't appear after a redeploy, which reads
        # as "the map is gone" rather than "re-upload the CSV in the
        # sidebar."
        st.markdown("**RTO & Dealership View / District Growth Map**")
        st.caption(
            "Uttar Pradesh dealer mapping not loaded -- upload "
            "data/up_rto_dealer_mapping.csv in the sidebar (\"Load data "
            "snapshot\" -> \"Uttar Pradesh dealer mapping\") to show this "
            "section. Lost on container restart just like data/vahan.db, "
            "so this needs a separate re-upload after every redeploy."
        )
    if dealer_map is not None:
        rto_seg_df = storage.load_records(
            scope=scope, state_code=state_code, y_axis="Rto", x_axis="Vehicle Category",
        )
        # Per-RTO Maker x Vehicle Category, month drill-down snapshots (see
        # jobs.fetch_up_rto_maker_data) -- the "rto" column, not row_label,
        # carries the RTO identity here (row_label is the maker). This is
        # what makes M&M's volume/growth/market share computable per
        # dealership; the RTO filter dropdown scopes it, same mechanism as
        # the state filter, confirmed live and cross-checked against
        # Rto x Month Wise's own totals.
        rto_maker_df = storage.load_records(
            scope=scope, state_code=state_code, y_axis="Maker", x_axis="Vehicle Category",
        )
        rto_maker_df = rto_maker_df[rto_maker_df["rto"] != ""]
        st.markdown("**RTO & Dealership View**")
        sub_state_choice = st.radio(
            "Sub-state", ["All"] + dealer_mapping.SUB_STATES,
            horizontal=True, key=f"{scope_label}_sub_state",
        )
        if rto_seg_df.empty:
            st.caption("No RTO x vehicle-category data yet.")
        elif rto_maker_df.empty or not current_period:
            st.caption("No per-RTO maker data yet -- run jobs.fetch_up_rto_maker_data.")
        else:
            rto_seg_df = dealer_mapping.apply_dealer_mapping(rto_seg_df, dealer_map)
            rto_latest_year = rto_seg_df["year"].astype(int).max()
            rto_year_df = rto_seg_df[rto_seg_df["year"].astype(int) == rto_latest_year]
            if sub_state_choice != "All":
                rto_year_df = rto_year_df[rto_year_df["sub_state"] == sub_state_choice]

            # Optional drill-down to one dealership and/or one RTO within
            # it, instead of always showing every dealership/RTO in the
            # selected sub-state. RTO options cascade from the dealership
            # choice (a dealership can cover several RTOs; an RTO belongs to
            # exactly one dealership) but either can be left on "All"
            # independently -- e.g. jump straight to a known RTO without
            # picking its dealership first.
            picker_col1, picker_col2 = st.columns(2)
            dealership_options = ["All"] + sorted(rto_year_df["dealership"].unique())
            dealership_choice = picker_col1.selectbox(
                "Dealership", dealership_options, key=f"{scope_label}_dealership",
            )
            rto_scope_df = (
                rto_year_df if dealership_choice == "All"
                else rto_year_df[rto_year_df["dealership"] == dealership_choice]
            )
            rto_options = ["All"] + sorted(rto_scope_df["row_label"].unique())
            rto_choice = picker_col2.selectbox(
                "RTO", rto_options, key=f"{scope_label}_rto",
            )

            mm_matcher = growth.exact_matcher("MAHINDRA & MAHINDRA LIMITED")
            yoy_period = (str(int(current_period[0]) - 1), current_period[1])
            sub_state_filter = None if sub_state_choice == "All" else sub_state_choice

            for seg_name, seg_def in active_segments.items():
                container = st.container(border=True)
                container.markdown(f"**{seg_name}** ({seg_def['row_label'].title()})")
                dealer_rollup = dealer_mapping.dealership_maker_rollup(
                    rto_maker_df, dealer_map, mm_matcher, seg_def["col_code"],
                    current_period, prior_period, yoy_period, sub_state=sub_state_filter,
                )
                if dealership_choice != "All":
                    dealer_rollup = dealer_rollup[dealer_rollup["Dealership"] == dealership_choice]
                dealer_rollup = dealer_rollup.rename(columns={
                    "Maker Volume": "M&M Volume",
                    "Maker MoM %": "M&M MoM %",
                    "Maker YoY %": "M&M YoY %",
                    "Market share %": "M&M Market share %",
                    "Share MoM (pts)": "M&M Share MoM (pts)",
                    "Share YoY (pts)": "M&M Share YoY (pts)",
                })
                dealer_rollup = dealer_rollup.sort_values("M&M Market share %", ascending=False)
                container.dataframe(
                    style_growth(dealer_rollup, [
                        "M&M MoM %", "M&M YoY %", "M&M Share MoM (pts)", "M&M Share YoY (pts)",
                    ]),
                    width="stretch", hide_index=True,
                    column_config={
                        "Total Volume": st.column_config.NumberColumn(format="%d"),
                        "M&M Volume": st.column_config.NumberColumn(format="%d"),
                        "M&M MoM %": st.column_config.NumberColumn(format="%+.1f%%"),
                        "M&M YoY %": st.column_config.NumberColumn(format="%+.1f%%"),
                        "M&M Market share %": st.column_config.NumberColumn(format="%.2f%%"),
                        "M&M Share MoM (pts)": st.column_config.NumberColumn(format="%+.2f"),
                        "M&M Share YoY (pts)": st.column_config.NumberColumn(format="%+.2f"),
                    },
                    key=f"{scope_label}_{seg_name}_dealer_rollup",
                )

                if rto_choice != "All":
                    # Every maker's volume/share *within just this one RTO*
                    # -- the drill-down one level below the dealership
                    # rollup above, for whichever single RTO was picked.
                    container.markdown(f"RTO detail -- **{rto_choice}**")
                    rto_maker_breakdown = dealer_mapping.rto_maker_detail(
                        rto_maker_df, rto_choice, seg_def["col_code"],
                        current_period, prior_period, yoy_period,
                    )
                    if rto_maker_breakdown.empty:
                        container.caption(
                            f"No {seg_name.lower()} registrations at this RTO "
                            f"in {current_period[1].title()} {current_period[0]}."
                        )
                    else:
                        container.dataframe(
                            style_growth(rto_maker_breakdown, [
                                "MoM %", "YoY %", "Share MoM (pts)", "Share YoY (pts)",
                            ]),
                            width="stretch", hide_index=True,
                            column_config={
                                "Volume": st.column_config.NumberColumn(format="%d"),
                                "Market share %": st.column_config.NumberColumn(format="%.2f%%"),
                                "MoM %": st.column_config.NumberColumn(format="%+.1f%%"),
                                "YoY %": st.column_config.NumberColumn(format="%+.1f%%"),
                                "Share MoM (pts)": st.column_config.NumberColumn(format="%+.2f"),
                                "Share YoY (pts)": st.column_config.NumberColumn(format="%+.2f"),
                            },
                            key=f"{scope_label}_{seg_name}_rto_maker_detail",
                        )

                with container.expander("RTO-level detail (annual)"):
                    seg_rows = rto_year_df[rto_year_df["col_label"].str.upper() == seg_def["col_code"]]
                    if dealership_choice != "All":
                        seg_rows = seg_rows[seg_rows["dealership"] == dealership_choice]
                    if rto_choice != "All":
                        seg_rows = seg_rows[seg_rows["row_label"] == rto_choice]
                    rto_detail = (
                        seg_rows[["row_label", "district", "dealership", "sub_state", "value"]]
                        .rename(columns={
                            "row_label": "RTO", "district": "District",
                            "dealership": "Dealership", "sub_state": "Sub-state",
                            "value": "Volume",
                        })
                        .sort_values("Volume", ascending=False)
                    )
                    st.dataframe(
                        rto_detail, width="stretch", hide_index=True,
                        column_config={"Volume": st.column_config.NumberColumn(format="%d")},
                        key=f"{scope_label}_{seg_name}_rto_detail",
                    )
            current_label = f"{current_period[1].title()} {current_period[0]}"
            prior_label = f"{prior_period[1].title()} {prior_period[0]}"
            st.caption(
                f"Total Volume = all makers' registrations in {current_label} "
                "across the dealership's RTOs (tractors included -- no maker "
                "exclusion here, unlike the Maker Watchlist). M&M Market "
                "share % = M&M Volume / Total Volume, for the currently "
                "selected sub-state (or all of UP if \"All\"). M&M MoM/YoY "
                f"and Share MoM/YoY compare {current_label} against "
                f"{prior_label} and against {current_period[1].title()} "
                f"{yoy_period[0]} respectively -- all three are true "
                "single-month snapshots via Vahan's RTO filter + month "
                "drill-down (see jobs.fetch_up_rto_maker_data), not "
                "YTD-vs-full-year comparisons. \"(no dealership assigned)\" "
                "covers RTOs with no dealership on file (mostly Western UP). "
                "The RTO-level detail expander is still the annual "
                "(YTD) Rto x Vehicle Category figure, for reference. Use "
                "the Dealership/RTO selectors above to narrow every table "
                "here to one dealership and/or one specific RTO; picking an "
                "RTO also adds a maker-by-maker breakdown for just that RTO."
            )

        # -------------------------------------------------------------
        # District growth map: YoY registrations, segment-aware (uses the
        # same per-RTO Maker x Vehicle Category data as the dealership
        # table, summed across all makers for the active segment(s)'
        # LMV/LGV code -- "All" means Personal+Commercial combined, same
        # as everywhere else in this dashboard, not literally every
        # vehicle category), rolled up from RTO to district via the same
        # mapping, plotted on real UP district boundaries
        # (data/up_districts.geojson, a third-party dataset -- see
        # up_map.py). Green = growth, red = degrowth.
        # -------------------------------------------------------------
        st.markdown("**District Growth Map**")
        geojson = up_map.load_up_geojson()
        if geojson is None:
            st.caption(f"No district boundary file at {up_map.GEOJSON_PATH}.")
        elif rto_maker_df.empty or not current_period:
            st.caption("No per-RTO maker data yet -- run jobs.fetch_up_rto_maker_data.")
        else:
            map_current = current_period
            map_yoy = (str(int(current_period[0]) - 1), current_period[1])
            map_col_codes = [seg_def["col_code"] for seg_def in active_segments.values()]
            district_growth = up_map.compute_district_growth(
                rto_maker_df, dealer_map, map_col_codes, map_current, map_yoy,
            )
            active_districts = (
                None if sub_state_choice == "All"
                else set(district_growth.loc[
                    district_growth["sub_state"] == sub_state_choice, "district"
                ])
            )
            seg_label = " + ".join(active_segments) if len(active_segments) > 1 else next(iter(active_segments))
            fig, unresolved = up_map.build_growth_choropleth(
                district_growth, geojson,
                title=f"{map_current[1].title()} {map_current[0]} vs "
                      f"{map_current[1].title()} {map_yoy[0]} — "
                      f"district-wise registration growth ({seg_label})"
                      f"{'' if sub_state_choice == 'All' else f', {sub_state_choice} highlighted'}",
                active_districts=active_districts,
            )
            if fig is None:
                st.caption("No districts with both a boundary match and prior-year data to compare.")
            else:
                st.plotly_chart(fig, width="stretch", key=f"{scope_label}_district_map")
            if unresolved:
                with st.expander(f"{len(unresolved)} district(s) not found in the boundary file"):
                    st.write(", ".join(unresolved))
            st.caption(
                f"YoY growth in {seg_label} registrations for "
                f"{map_current[1].title()} {map_current[0]}, summed across "
                "all makers for the selected segment(s)' vehicle category "
                "(LMV/LGV), aggregated from RTO to district via "
                "config.UP_DEALER_MAPPING_PATH. Uses the same per-RTO data "
                "as the dealership table above, so it now respects the "
                "Segment selector at the top of the page instead of always "
                "combining every vehicle category. District boundaries: "
                "udit-001/india-maps-data (public GeoJSON, not from "
                "Vahan)."
            )


for i, (scope_label, scope, state_code) in enumerate(config.PINNED_SCOPES):
    render_scope(scope_label, scope, state_code)
    if i < len(config.PINNED_SCOPES) - 1:
        st.divider()

st.divider()
st.subheader("Stored reports")
st.dataframe(available, width="stretch", hide_index=True)
