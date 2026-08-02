"""Month-over-month and year-over-year growth calculations.

Works on the long-format rows stored by vahan_dashboard.storage for any
"X=Month Wise" job (row_label, col_label, value, year). "Latest month" is
whatever the last month column present for the most recent year is --
Vahan simply doesn't render columns for months that haven't happened yet,
so the last column in the current year's fetch is the current reporting
month.

CAUTION for annual_segment_share / annual_group_share: these work on jobs
with NO month dimension (e.g. Vehicle Category x Fuel), so the "value" for
the current year is whatever Vahan has accumulated so far this year (a
partial-year, year-to-date total), while the prior year's "value" is a
complete 12-month total. Comparing those two totals directly as a plain
volume YoY % is invalid -- a 7-month total will always look like severe
degrowth against a 12-month total regardless of the real trend. These
functions still return prior_share_pct / yoy_pts (percentage-point
change), which is far less distorted since both years' shares are
computed the same way *within* their own period, but callers should never
present a raw value-vs-value YoY comparison from these two functions
without clearly labeling the current year as year-to-date (see app.py's
`ytd_label`). This surfaced as a real user-facing bug once (Fuel Overview
briefly showed strong "degrowth" that was actually a Jan-Jul vs Jan-Dec
comparison artifact) -- don't reintroduce it.

mom_segment_share / mom_group_share sidestep this: the Vahan page has a
separate month drill-down selector (independent of the Y/X axis choice --
see scraper.set_month_drilldown) that narrows an otherwise month-less job
down to one specific month, so "this month" and "last month" are both
true single-month totals, directly comparable. Callers must fetch both
month snapshots (current + prior_month()) and tag rows with a "month"
column for these functions to filter on.
"""

from __future__ import annotations

import pandas as pd

from vahan_dashboard import config


def exact_matcher(label: str):
    target = label.strip().upper()
    return lambda x: str(x).strip().upper() == target


def keyword_matcher(keywords: list[str]):
    upper_keywords = [k.upper() for k in keywords]
    return lambda x: any(k in str(x).upper() for k in upper_keywords)


def exact_set_matcher(values: list[str]):
    """Like exact_matcher, but true if the value equals ANY of several
    exact strings (not a substring match) -- for groups like FUEL_GROUPS
    made of several precise raw values that must not overlap.
    """
    upper_values = {v.strip().upper() for v in values}
    return lambda x: str(x).strip().upper() in upper_values


def matched_row_labels(df: pd.DataFrame, row_matcher) -> list[str]:
    if df.empty:
        return []
    return sorted(df.loc[df["row_label"].apply(row_matcher), "row_label"].unique())


def month_wise_totals(df: pd.DataFrame, row_matcher) -> dict[str, dict[str, float]]:
    """Sum matched rows' values per (year, month), ignoring the TOTAL column.

    Returns {year_str: {MONTH_ABBR: value}}.
    """
    if df.empty:
        return {}
    matched = df[df["row_label"].apply(row_matcher)]
    matched = matched[matched["col_label"].str.upper().isin(config.MONTH_ORDER)]
    if matched.empty:
        return {}
    result: dict[str, dict[str, float]] = {}
    for yr, g in matched.groupby(matched["year"].astype(str)):
        result[yr] = g.groupby(g["col_label"].str.upper())["value"].sum().to_dict()
    return result


def compute_growth(series_by_year: dict[str, dict[str, float]]) -> dict | None:
    """Given {year: {month: value}}, compute MoM and YoY growth off the
    latest available month. Returns None if there isn't enough data.
    """
    if not series_by_year:
        return None
    years_sorted = sorted(series_by_year, key=int)
    latest_year = years_sorted[-1]
    latest_series = series_by_year[latest_year]
    months_present = [m for m in config.MONTH_ORDER if m in latest_series]
    if not months_present:
        return None

    latest_month = months_present[-1]
    latest_value = latest_series[latest_month]
    idx = config.MONTH_ORDER.index(latest_month)

    if idx > 0:
        mom_month = config.MONTH_ORDER[idx - 1]
        mom_value = latest_series.get(mom_month)
    else:
        mom_month = "DEC"
        prior_year = str(int(latest_year) - 1)
        mom_value = series_by_year.get(prior_year, {}).get("DEC")

    yoy_year = str(int(latest_year) - 1)
    yoy_value = series_by_year.get(yoy_year, {}).get(latest_month)

    def pct(curr, prev):
        if prev is None or prev == 0:
            return None
        return (curr - prev) / prev * 100

    return {
        "latest_year": latest_year,
        "latest_month": latest_month,
        "latest_value": latest_value,
        "mom_month": mom_month,
        "mom_value": mom_value,
        "mom_pct": pct(latest_value, mom_value),
        "yoy_year": yoy_year,
        "yoy_value": yoy_value,
        "yoy_pct": pct(latest_value, yoy_value),
        "series_by_year": series_by_year,
    }


def growth_for(df: pd.DataFrame, row_matcher) -> dict | None:
    """Convenience: month_wise_totals + compute_growth in one call."""
    return compute_growth(month_wise_totals(df, row_matcher))


def market_totals(df: pd.DataFrame) -> dict[str, dict[str, float]]:
    """Sum EVERY row's value per (year, month) -- i.e. the whole market a
    Maker x Month Wise frame covers (national or a given state's scope).
    """
    return month_wise_totals(df, lambda _row: True)


def market_share_growth(df: pd.DataFrame, row_matcher) -> dict | None:
    """Current-month and prior-month market share (%) for the rows matched
    by row_matcher, and the point change between them. Reuses
    compute_growth purely to get the latest/prior month + year figured out
    consistently (including the December-of-prior-year case for January).
    Returns None if there isn't enough data for either the maker or the
    market total.
    """
    maker_series = month_wise_totals(df, row_matcher)
    g = compute_growth(maker_series)
    if g is None:
        return None
    market_series = market_totals(df)

    if config.MONTH_ORDER.index(g["latest_month"]) > 0:
        mom_year = g["latest_year"]
    else:
        mom_year = str(int(g["latest_year"]) - 1)

    def share(year: str, month: str) -> float | None:
        total = market_series.get(year, {}).get(month)
        value = maker_series.get(year, {}).get(month)
        if not total or value is None:
            return None
        return value / total * 100

    current_share = share(g["latest_year"], g["latest_month"])
    prior_share = share(mom_year, g["mom_month"])
    share_growth_pts = (
        current_share - prior_share
        if current_share is not None and prior_share is not None
        else None
    )
    yoy_share = share(g["yoy_year"], g["latest_month"])
    yoy_share_pts = (
        current_share - yoy_share
        if current_share is not None and yoy_share is not None
        else None
    )
    return {
        "latest_month": g["latest_month"],
        "latest_year": g["latest_year"],
        "mom_month": g["mom_month"],
        "mom_year": mom_year,
        "current_share": current_share,
        "prior_share": prior_share,
        "share_growth_pts": share_growth_pts,
        "yoy_year": g["yoy_year"],
        "yoy_share": yoy_share,
        "yoy_share_pts": yoy_share_pts,
    }


def annual_segment_share(
    df: pd.DataFrame, row_matcher, col_code: str, exclude_matcher=None
) -> dict | None:
    """Market share within one segment for the latest year in a Maker x
    Vehicle Category frame, plus the prior year's share and the point
    change between them (YoY -- there's no month dimension in this job,
    so no MoM here; see market_share_growth for the all-categories
    monthly equivalent). A matched maker's registrations under col_code /
    *all* makers' registrations under col_code. If exclude_matcher is
    given, matching rows (e.g. tractor/farm-equipment entities) are
    dropped from both the numerator and the total-market denominator
    before computing anything, for both years.
    """
    if df.empty:
        return None
    years_present = sorted(df["year"].astype(int).unique())
    latest_year = years_present[-1]
    prior_year = latest_year - 1

    def share_for(yr: int):
        year_df = df[df["year"].astype(int) == yr]
        if exclude_matcher is not None:
            year_df = year_df[~year_df["row_label"].apply(exclude_matcher)]
        total_market = year_df.loc[year_df["col_label"].str.upper() == col_code, "value"].sum()
        matched_rows = year_df[year_df["row_label"].apply(row_matcher)]
        value = matched_rows.loc[matched_rows["col_label"].str.upper() == col_code, "value"].sum()
        share = (value / total_market * 100) if total_market else None
        return value, total_market, share, sorted(matched_rows["row_label"].unique())

    value, total_market, share_pct, matched_entities = share_for(latest_year)
    if prior_year in years_present:
        _, _, prior_share_pct, _ = share_for(prior_year)
    else:
        prior_share_pct = None

    yoy_pts = (
        share_pct - prior_share_pct
        if share_pct is not None and prior_share_pct is not None
        else None
    )

    return {
        "year": int(latest_year),
        "value": value,
        "total_market": total_market,
        "share_pct": share_pct,
        "matched_entities": matched_entities,
        "prior_year": int(prior_year),
        "prior_share_pct": prior_share_pct,
        "yoy_pts": yoy_pts,
    }


def annual_group_share(df: pd.DataFrame, row_matcher, col_matcher) -> dict | None:
    """Like annual_segment_share, but for frames where the "group" being
    measured is a set of COLUMN values (e.g. a fuel group) within rows
    matched by row_matcher (e.g. one segment), rather than a single exact
    column code. Market share = matched value / the matched rows' TOTAL
    column, for the latest year and the year before it.
    """
    if df.empty:
        return None
    years_present = sorted(df["year"].astype(int).unique())
    latest_year = years_present[-1]
    prior_year = latest_year - 1

    def compute(yr: int):
        year_df = df[df["year"].astype(int) == yr]
        matched_rows = year_df[year_df["row_label"].apply(row_matcher)]
        total = matched_rows.loc[matched_rows["col_label"].str.upper() == "TOTAL", "value"].sum()
        value = matched_rows.loc[matched_rows["col_label"].apply(col_matcher), "value"].sum()
        share = (value / total * 100) if total else None
        return value, total, share

    value, total, share_pct = compute(latest_year)
    if prior_year in years_present:
        prior_value, prior_total, prior_share_pct = compute(prior_year)
    else:
        prior_value = prior_total = prior_share_pct = None

    yoy_value_pct = (
        (value - prior_value) / prior_value * 100
        if prior_value else None
    )
    yoy_share_pts = (
        share_pct - prior_share_pct
        if share_pct is not None and prior_share_pct is not None
        else None
    )

    return {
        "year": int(latest_year),
        "value": value,
        "total": total,
        "share_pct": share_pct,
        "prior_year": int(prior_year),
        "prior_value": prior_value,
        "prior_share_pct": prior_share_pct,
        "yoy_value_pct": yoy_value_pct,
        "yoy_share_pts": yoy_share_pts,
    }


def prior_month(year: str, month: str) -> tuple[str, str]:
    """(year, month) of the calendar month before the given one, wrapping
    December of the prior year for January -- e.g. ("2026","JAN") ->
    ("2025","DEC"). month must be a config.MONTH_ORDER abbreviation.
    """
    idx = config.MONTH_ORDER.index(month.upper())
    if idx == 0:
        return str(int(year) - 1), "DEC"
    return year, config.MONTH_ORDER[idx - 1]


def mom_segment_share(
    df: pd.DataFrame, row_matcher, col_code: str,
    current: tuple[str, str], prior: tuple[str, str],
    exclude_matcher=None,
) -> dict | None:
    """Like annual_segment_share, but comparing two specific (year, month)
    snapshots from the month drill-down selector (df rows tagged with a
    non-empty "month" column -- see scraper.set_month_drilldown) instead of
    two full years. This is what makes MoM possible for jobs (Maker x
    Vehicle Category, Maker x Fuel) that have no Month-Wise X-axis of their
    own. current/prior are (year, month) tuples, e.g. ("2026","JUL") and
    ("2026","JUN"); prior may fall in the year before (see prior_month()).
    """
    if df.empty:
        return None

    def share_for(yr: str, mo: str):
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        if exclude_matcher is not None:
            snap = snap[~snap["row_label"].apply(exclude_matcher)]
        total_market = snap.loc[snap["col_label"].str.upper() == col_code, "value"].sum()
        matched_rows = snap[snap["row_label"].apply(row_matcher)]
        value = matched_rows.loc[matched_rows["col_label"].str.upper() == col_code, "value"].sum()
        share = (value / total_market * 100) if total_market else None
        return value, total_market, share

    cur_year, cur_month = current
    prior_year, prior_mo = prior
    value, total_market, share_pct = share_for(cur_year, cur_month)
    _, _, prior_share_pct = share_for(prior_year, prior_mo)
    if not total_market:
        return None

    mom_pts = (
        share_pct - prior_share_pct
        if share_pct is not None and prior_share_pct is not None
        else None
    )
    return {
        "year": int(cur_year),
        "month": cur_month,
        "value": value,
        "total_market": total_market,
        "share_pct": share_pct,
        "prior_year": int(prior_year),
        "prior_month": prior_mo,
        "prior_share_pct": prior_share_pct,
        "mom_pts": mom_pts,
    }


def mom_group_share(
    df: pd.DataFrame, row_matcher, col_matcher,
    current: tuple[str, str], prior: tuple[str, str],
) -> dict | None:
    """Like annual_group_share, but comparing two specific (year, month)
    drill-down snapshots (see mom_segment_share) instead of two full years.
    """
    if df.empty:
        return None

    def compute(yr: str, mo: str):
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        matched_rows = snap[snap["row_label"].apply(row_matcher)]
        total = matched_rows.loc[matched_rows["col_label"].str.upper() == "TOTAL", "value"].sum()
        value = matched_rows.loc[matched_rows["col_label"].apply(col_matcher), "value"].sum()
        share = (value / total * 100) if total else None
        return value, total, share

    cur_year, cur_month = current
    prior_year, prior_mo = prior
    value, total, share_pct = compute(cur_year, cur_month)
    if not total:
        return None
    _, _, prior_share_pct = compute(prior_year, prior_mo)

    mom_pts = (
        share_pct - prior_share_pct
        if share_pct is not None and prior_share_pct is not None
        else None
    )
    return {
        "year": int(cur_year),
        "month": cur_month,
        "value": value,
        "total": total,
        "share_pct": share_pct,
        "prior_year": int(prior_year),
        "prior_month": prior_mo,
        "prior_share_pct": prior_share_pct,
        "mom_pts": mom_pts,
    }


def mom_maker_group_share(
    df: pd.DataFrame, row_matcher, col_matcher,
    current: tuple[str, str], prior: tuple[str, str],
    exclude_matcher=None,
) -> dict | None:
    """A maker's (row_matcher) share of a column GROUP (col_matcher, e.g. a
    fuel group) within the WHOLE denominator -- all rows' volume in that
    group, not just the matched maker's own total -- for two specific
    (year, month) drill-down snapshots. This is the MoM counterpart to the
    Fuel-wise Maker Watchlist's annual calculation (a maker's registrations
    in a fuel group / *all* makers' registrations in that fuel group,
    within one segment). Do NOT confuse with mom_group_share, which shares
    against the matched ROWS' own TOTAL column (a maker's fuel *mix*, not
    its share of the fuel's total market) -- that denominator is wrong here.
    """
    if df.empty:
        return None

    def share_for(yr: str, mo: str):
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        if exclude_matcher is not None:
            snap = snap[~snap["row_label"].apply(exclude_matcher)]
        total_market = snap.loc[snap["col_label"].apply(col_matcher), "value"].sum()
        matched_rows = snap[snap["row_label"].apply(row_matcher)]
        value = matched_rows.loc[matched_rows["col_label"].apply(col_matcher), "value"].sum()
        share = (value / total_market * 100) if total_market else None
        return value, total_market, share

    cur_year, cur_month = current
    prior_year, prior_mo = prior
    value, total_market, share_pct = share_for(cur_year, cur_month)
    if not total_market:
        return None
    _, _, prior_share_pct = share_for(prior_year, prior_mo)

    mom_pts = (
        share_pct - prior_share_pct
        if share_pct is not None and prior_share_pct is not None
        else None
    )
    return {
        "year": int(cur_year),
        "month": cur_month,
        "value": value,
        "total_market": total_market,
        "share_pct": share_pct,
        "prior_year": int(prior_year),
        "prior_month": prior_mo,
        "prior_share_pct": prior_share_pct,
        "mom_pts": mom_pts,
    }


def segment_month_table(df: pd.DataFrame, maker_matcher, exclude_matcher=None) -> pd.DataFrame:
    """One comprehensive Jan-Dec + Total table: TIV (every maker's volume),
    a matched maker's volume, and Market Share % for both years present in
    df side by side, plus MoM and YoY growth (volume % and market-share
    pts) -- the redesigned dashboard's single monthly table, replacing the
    old separate Segment Overview cards + trend line charts.

    df must be a segment(+optionally fuel)-scoped Maker x Month Wise frame
    (see jobs.SEGMENT_MAKER_MONTH_JOBS / fetch_fuel_scoped_month_data) with
    exactly two years of data -- the requested year and the one before it,
    both already present as columns in the SAME row for a given calendar
    month, which is what makes YoY a same-row comparison needing no lookup
    at all (just latest year's value vs prior year's, right there).

    If exclude_matcher is given (e.g. growth.keyword_matcher(config.TRACTOR_EXCLUDE_KEYWORDS)),
    matching rows are dropped before computing anything -- from BOTH the
    TIV denominator and the M&M numerator, same convention as
    annual_segment_share/dealership_maker_rollup elsewhere in this
    dashboard. Farm-equipment/tractor entities show up even under the LMV
    (Personal) vehicle-category filter, which otherwise inflates TIV with
    volume that isn't really part of the passenger/commercial market this
    table is meant to represent.

    MoM instead compares each month against the row above it (the
    preceding calendar month) -- except January, which wraps to the
    DECEMBER row's *prior-year* column (year-over-year data laid out side
    by side in this same table, not a separate lookup), same wraparound as
    prior_month(). The Total row gets YoY (full year vs full year) but no
    MoM -- "the month before the total" isn't a meaningful concept.

    Returns columns: Month, "{prior_year} TIV", "{prior_year} M&M",
    "{prior_year} Market Share", "{latest_year} TIV", "{latest_year} M&M",
    "{latest_year} Market Share", "MoM Vol Growth", "MoM MS Growth",
    "YoY Vol Growth", "YoY MS Growth". Empty DataFrame if df doesn't have
    both years.
    """
    if df.empty:
        return pd.DataFrame()
    if exclude_matcher is not None:
        df = df[~df["row_label"].apply(exclude_matcher)]
    years_present = sorted(df["year"].astype(int).unique())
    if len(years_present) < 2:
        return pd.DataFrame()
    prior_yr, latest_yr = years_present[-2], years_present[-1]

    tiv_by_year = market_totals(df)
    mm_by_year = month_wise_totals(df, maker_matcher)

    def get(series: dict, yr: int, mo: str) -> float | None:
        return series.get(str(yr), {}).get(mo)

    # month_wise_totals/market_totals deliberately drop Vahan's own "TOTAL"
    # column (see month_wise_totals' docstring), so the Total row here is
    # built by summing whatever months are actually present instead --
    # mathematically the same number, and it naturally comes out as a
    # partial-year (YTD) sum for the still-in-progress latest year rather
    # than needing a separate fetch.
    def year_total(series: dict, yr: int) -> float | None:
        months = series.get(str(yr), {})
        return sum(months.values()) if months else None

    rows = []
    for mo in config.MONTH_ORDER:
        row = {"Month": mo.title()}
        for yr in (prior_yr, latest_yr):
            tiv = get(tiv_by_year, yr, mo)
            mm = get(mm_by_year, yr, mo)
            share = (mm / tiv * 100) if tiv else None
            row[f"{yr} TIV"] = tiv
            row[f"{yr} M&M"] = mm
            row[f"{yr} Market Share"] = round(share, 2) if share is not None else None
        rows.append(row)

    total_row = {"Month": "Total"}
    for yr in (prior_yr, latest_yr):
        tiv = year_total(tiv_by_year, yr)
        mm = year_total(mm_by_year, yr)
        share = (mm / tiv * 100) if tiv else None
        total_row[f"{yr} TIV"] = tiv
        total_row[f"{yr} M&M"] = mm
        total_row[f"{yr} Market Share"] = round(share, 2) if share is not None else None
    rows.append(total_row)

    table = pd.DataFrame(rows)

    def pct(cur, prev):
        return (cur - prev) / prev * 100 if prev else None

    def pts(cur, prev):
        return cur - prev if cur is not None and prev is not None else None

    table["YoY Vol Growth"] = table.apply(
        lambda r: pct(r[f"{latest_yr} TIV"], r[f"{prior_yr} TIV"]), axis=1,
    )
    table["YoY MS Growth"] = table.apply(
        lambda r: pts(r[f"{latest_yr} Market Share"], r[f"{prior_yr} Market Share"]),
        axis=1,
    )

    mom_vol: list[float | None] = []
    mom_ms: list[float | None] = []
    for i in range(len(config.MONTH_ORDER)):
        cur_tiv = table.loc[i, f"{latest_yr} TIV"]
        cur_ms = table.loc[i, f"{latest_yr} Market Share"]
        if i == 0:
            prev_tiv = table.loc[11, f"{prior_yr} TIV"]
            prev_ms = table.loc[11, f"{prior_yr} Market Share"]
        else:
            prev_tiv = table.loc[i - 1, f"{latest_yr} TIV"]
            prev_ms = table.loc[i - 1, f"{latest_yr} Market Share"]
        mom_vol.append(pct(cur_tiv, prev_tiv))
        mom_ms.append(pts(cur_ms, prev_ms))
    table["MoM Vol Growth"] = mom_vol + [None]  # no MoM for the Total row
    table["MoM MS Growth"] = mom_ms + [None]

    return table[
        ["Month", f"{prior_yr} TIV", f"{prior_yr} M&M", f"{prior_yr} Market Share",
         f"{latest_yr} TIV", f"{latest_yr} M&M", f"{latest_yr} Market Share",
         "MoM Vol Growth", "MoM MS Growth", "YoY Vol Growth", "YoY MS Growth"]
    ]
