"""Loads the Uttar Pradesh RTO -> Sub-State / District / Dealership mapping.

This is UP-specific (unlike mapping.py's generic org_zone mechanism, which
covers any state with a single zone label) since it carries three attributes
per RTO and is only currently filled in for Uttar Pradesh. RTO names here
are transcribed from the user-supplied dealership territory sheet and
verified to match Vahan's own Y=Rto row_label values exactly (case and all)
for every one of UP's 76 RTOs, so joining is a plain exact match -- no
fuzzy matching needed.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from vahan_dashboard import config

REQUIRED_COLUMNS = {"rto_name", "sub_state", "district", "dealership"}

SUB_STATES = ["Western UP", "Central & Eastern UP"]


def load_dealer_mapping() -> pd.DataFrame | None:
    """Returns a DataFrame with columns rto_name, sub_state, district,
    dealership (dealership may be blank for unmapped RTOs), or None if the
    mapping file doesn't exist.
    """
    path = Path(config.UP_DEALER_MAPPING_PATH)
    if not path.exists():
        return None
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(
            f"{path} is missing required column(s): {sorted(missing)}"
        )
    df["rto_name_key"] = df["rto_name"].str.strip().str.upper()
    df["dealership"] = df["dealership"].str.strip()
    df["district"] = df["district"].str.strip()
    df["sub_state"] = df["sub_state"].str.strip()
    return df


def _apply_dealer_mapping(df: pd.DataFrame, mapping: pd.DataFrame, key_col: str) -> pd.DataFrame:
    lookup = mapping.set_index("rto_name_key")[["sub_state", "district", "dealership"]]
    keys = df[key_col].str.strip().str.upper()
    joined = keys.map(lookup.to_dict("index"))
    out = df.copy()
    out["sub_state"] = joined.apply(lambda d: d["sub_state"] if d else "(unmapped)")
    out["district"] = joined.apply(lambda d: d["district"] if d else "(unmapped)")
    out["dealership"] = joined.apply(
        lambda d: (d["dealership"] if d and d["dealership"] else "(no dealership assigned)")
        if d else "(unmapped)"
    )
    return out


def apply_dealer_mapping(df: pd.DataFrame, mapping: pd.DataFrame) -> pd.DataFrame:
    """Adds sub_state / district / dealership columns to df (which must have
    a "row_label" column of RTO names) by joining against the mapping.
    Unmapped RTOs (row_label not found) get "(unmapped)" in every new
    column; RTOs with no dealership assigned (blank in the source sheet,
    e.g. most of Western UP) get "(no dealership assigned)" specifically.
    """
    return _apply_dealer_mapping(df, mapping, "row_label")


def apply_dealer_mapping_by_rto_col(df: pd.DataFrame, mapping: pd.DataFrame) -> pd.DataFrame:
    """Like apply_dealer_mapping, but joins on an "rto" column instead of
    "row_label" -- for frames where row_label is something else (e.g. a
    maker name, from jobs.fetch_up_rto_maker_data) and the RTO identity
    lives in its own column.
    """
    return _apply_dealer_mapping(df, mapping, "rto")


def dealership_maker_rollup(
    rto_maker_df: pd.DataFrame, mapping: pd.DataFrame,
    maker_matcher, col_code: str,
    current: tuple[str, str], prior: tuple[str, str], yoy: tuple[str, str],
    sub_state: str | None = None,
) -> pd.DataFrame:
    """Roll up per-RTO Maker x Vehicle Category month drill-down data (see
    jobs.fetch_up_rto_maker_data -- row_label is a MAKER there, RTO
    identity lives in an "rto" column) to dealership level, for one
    segment (col_code = "LMV" or "LGV"). current/prior/yoy are (year,
    month) tuples picking which of the three fetched snapshots feeds each
    comparison point (MoM uses current vs prior, YoY uses current vs yoy).
    sub_state, if given, restricts to RTOs in that sub-state first.

    Returns one row per dealership: Dealership, RTOs, Total Volume, Maker
    Volume, Maker MoM/YoY % (volume growth), Market share % (Maker Volume
    / Total Volume, i.e. all makers combined, within that dealership's
    RTOs), and Share MoM/YoY (pts).
    """
    df = rto_maker_df[rto_maker_df["col_label"].str.upper() == col_code]
    df = apply_dealer_mapping_by_rto_col(df, mapping)
    if sub_state:
        df = df[df["sub_state"] == sub_state]

    def snapshot(period: tuple[str, str]):
        yr, mo = period
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        if snap.empty:
            # A genuinely empty snap (e.g. this (year, month) was never
            # fetched for this RTO/segment) isn't just "0 rows" here --
            # snap[snap["row_label"].apply(...)] on an already-empty frame
            # collapses to 0 COLUMNS in this pandas version, and
            # .groupby("dealership") on that raises KeyError rather than
            # returning an empty result. Short-circuit before that happens.
            empty = pd.Series(dtype="float64")
            return empty, empty, pd.Series(dtype="int64")
        total = snap.groupby("dealership")["value"].sum()
        maker = snap[snap["row_label"].apply(maker_matcher)].groupby("dealership")["value"].sum()
        rtos = snap.groupby("dealership")["rto"].nunique()
        return total, maker, rtos

    cur_total, cur_maker, cur_rtos = snapshot(current)
    prior_total, prior_maker, _ = snapshot(prior)
    yoy_total, yoy_maker, _ = snapshot(yoy)

    rows = []
    for dealership in cur_total.index:
        total = cur_total.get(dealership, 0)
        maker_val = cur_maker.get(dealership, 0)
        share = (maker_val / total * 100) if total else None

        p_maker = prior_maker.get(dealership, 0)
        p_total = prior_total.get(dealership, 0)
        p_share = (p_maker / p_total * 100) if p_total else None

        y_maker = yoy_maker.get(dealership, 0)
        y_total = yoy_total.get(dealership, 0)
        y_share = (y_maker / y_total * 100) if y_total else None

        rows.append({
            "Dealership": dealership,
            "RTOs": int(cur_rtos.get(dealership, 0)),
            "Total Volume": total,
            "Maker Volume": maker_val,
            "Maker MoM %": ((maker_val - p_maker) / p_maker * 100) if p_maker else None,
            "Maker YoY %": ((maker_val - y_maker) / y_maker * 100) if y_maker else None,
            "Market share %": round(share, 2) if share is not None else None,
            "Share MoM (pts)": (
                round(share - p_share, 2) if share is not None and p_share is not None else None
            ),
            "Share YoY (pts)": (
                round(share - y_share, 2) if share is not None and y_share is not None else None
            ),
        })
    return pd.DataFrame(rows)


def rto_level_rollup(
    rto_maker_df: pd.DataFrame, mapping: pd.DataFrame,
    maker_matcher, col_code: str,
    current: tuple[str, str], prior: tuple[str, str], yoy: tuple[str, str],
    sub_state: str | None = None,
) -> pd.DataFrame:
    """Like dealership_maker_rollup, but one row per RTO instead of
    aggregated up to dealership level -- the "by RTO" row-granularity
    option for the redesigned RTO/Dealership table (dealership_maker_rollup
    remains the "by Dealership" option, same underlying snapshots). Same
    three-snapshot mechanism, same metrics, plus a "Matching Dealership"
    column showing which dealership that RTO maps to (or "(no dealership
    assigned)"/"(unmapped)", same convention as everywhere else here).

    Returns one row per RTO: RTO, Matching Dealership, Total Volume, Maker
    Volume, Maker MoM/YoY % (volume growth), Market share % (Maker Volume /
    Total Volume, within that RTO only), and Share MoM/YoY (pts).
    """
    df = rto_maker_df[rto_maker_df["col_label"].str.upper() == col_code]
    df = apply_dealer_mapping_by_rto_col(df, mapping)
    if sub_state:
        df = df[df["sub_state"] == sub_state]

    def snapshot(period: tuple[str, str]):
        yr, mo = period
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        if snap.empty:
            # See dealership_maker_rollup's identical guard -- an already-
            # empty snap collapses to 0 columns once filtered again by
            # row_label, and .groupby("rto") on that raises KeyError
            # instead of returning an empty result.
            empty = pd.Series(dtype="float64")
            return empty, empty
        total = snap.groupby("rto")["value"].sum()
        maker = snap[snap["row_label"].apply(maker_matcher)].groupby("rto")["value"].sum()
        return total, maker

    cur_total, cur_maker = snapshot(current)
    prior_total, prior_maker = snapshot(prior)
    yoy_total, yoy_maker = snapshot(yoy)
    dealership_by_rto = df.drop_duplicates("rto").set_index("rto")["dealership"]

    rows = []
    for rto in cur_total.index:
        total = cur_total.get(rto, 0)
        maker_val = cur_maker.get(rto, 0)
        share = (maker_val / total * 100) if total else None

        p_maker = prior_maker.get(rto, 0)
        p_total = prior_total.get(rto, 0)
        p_share = (p_maker / p_total * 100) if p_total else None

        y_maker = yoy_maker.get(rto, 0)
        y_total = yoy_total.get(rto, 0)
        y_share = (y_maker / y_total * 100) if y_total else None

        rows.append({
            "RTO": rto,
            "Matching Dealership": dealership_by_rto.get(rto, "(unmapped)"),
            "Total Volume": total,
            "Maker Volume": maker_val,
            "Maker MoM %": ((maker_val - p_maker) / p_maker * 100) if p_maker else None,
            "Maker YoY %": ((maker_val - y_maker) / y_maker * 100) if y_maker else None,
            "Market share %": round(share, 2) if share is not None else None,
            "Share MoM (pts)": (
                round(share - p_share, 2) if share is not None and p_share is not None else None
            ),
            "Share YoY (pts)": (
                round(share - y_share, 2) if share is not None and y_share is not None else None
            ),
        })
    return pd.DataFrame(rows)


def rto_maker_detail(
    rto_maker_df: pd.DataFrame, rto_name: str, col_code: str,
    current: tuple[str, str], prior: tuple[str, str], yoy: tuple[str, str],
) -> pd.DataFrame:
    """Every maker's volume and market share *within a single RTO*, for one
    segment (col_code = "LMV" or "LGV") -- the drill-down one level below
    dealership_maker_rollup, once a user has picked a specific RTO rather
    than viewing its whole dealership. Same three-snapshot mechanism (see
    jobs.fetch_up_rto_maker_data): current/prior for MoM, current/yoy for
    YoY. Market share % here is a maker's volume / all makers' volume
    within just this one RTO (tractors included -- no exclusion, same as
    dealership_maker_rollup and the RTO-level Total Volume it's built on).

    Returns one row per maker that had any volume in the current snapshot:
    Maker, Volume, Market share %, MoM %, YoY %, Share MoM (pts), Share YoY
    (pts) -- sorted by Volume descending.
    """
    rto_key = rto_name.strip().upper()
    df = rto_maker_df[
        (rto_maker_df["col_label"].str.upper() == col_code)
        & (rto_maker_df["rto"].str.strip().str.upper() == rto_key)
    ]

    def snapshot(period: tuple[str, str]) -> pd.Series:
        yr, mo = period
        snap = df[(df["year"].astype(str) == str(yr)) & (df["month"] == mo)]
        return snap.groupby("row_label")["value"].sum()

    cur = snapshot(current)
    prior_s = snapshot(prior)
    yoy_s = snapshot(yoy)
    # Vahan's Maker x Vehicle Category grid lists every manufacturer it
    # knows about, even ones with zero registrations at this RTO this month
    # -- keeping those rows would bury the makers who actually sold here
    # under ~60 rows of zeros for a single RTO's worth of data.
    cur_total, prior_total, yoy_total = cur.sum(), prior_s.sum(), yoy_s.sum()
    cur = cur[cur > 0]

    rows = []
    for maker in cur.index:
        val = cur.get(maker, 0)
        share = (val / cur_total * 100) if cur_total else None

        p_val = prior_s.get(maker, 0)
        p_share = (p_val / prior_total * 100) if prior_total else None

        y_val = yoy_s.get(maker, 0)
        y_share = (y_val / yoy_total * 100) if yoy_total else None

        rows.append({
            "Maker": maker,
            "Volume": val,
            "Market share %": round(share, 2) if share is not None else None,
            "MoM %": ((val - p_val) / p_val * 100) if p_val else None,
            "YoY %": ((val - y_val) / y_val * 100) if y_val else None,
            "Share MoM (pts)": (
                round(share - p_share, 2) if share is not None and p_share is not None else None
            ),
            "Share YoY (pts)": (
                round(share - y_share, 2) if share is not None and y_share is not None else None
            ),
        })
    columns = [
        "Maker", "Volume", "Market share %", "MoM %", "YoY %",
        "Share MoM (pts)", "Share YoY (pts)",
    ]
    if not rows:
        # A small RTO can genuinely have zero registrations in one segment
        # this month (e.g. no Commercial/LGV sales at all) -- pd.DataFrame([])
        # would otherwise come back with no columns whatsoever, and
        # .sort_values("Volume") crashes on that (KeyError locally, seen as
        # an AttributeError on Streamlit Cloud's pandas version -- same root
        # cause, just a version-dependent error message on an empty frame).
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows, columns=columns).sort_values("Volume", ascending=False)
