"""Loads the user's own RTO -> organization zone/territory mapping, if any.

See build_rto_mapping_template.py for generating a starting point and
README.md for the expected file layout.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from vahan_dashboard import config

REQUIRED_COLUMNS = {"state_code", "rto_name", "org_zone"}


def load_rto_mapping() -> pd.DataFrame | None:
    """Returns a DataFrame with columns state_code, rto_name, org_zone (plus
    whatever else the file has), or None if no mapping file exists yet.
    """
    path = Path(config.RTO_MAPPING_PATH)
    if not path.exists():
        return None
    df = pd.read_csv(path, dtype=str)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(
            f"{path} is missing required column(s): {sorted(missing)}"
        )
    df["rto_name_key"] = df["rto_name"].str.strip().str.upper()
    df["org_zone"] = df["org_zone"].fillna("").str.strip()
    return df


def apply_zone_mapping(
    df: pd.DataFrame, mapping: pd.DataFrame, state_code: str
) -> pd.DataFrame:
    """Adds an "org_zone" column to df (which must have a "row_label" column
    of RTO names) by joining against the mapping for the given state.
    Unmapped or blank-zone RTOs get "(unmapped)".
    """
    state_map = mapping[mapping["state_code"] == state_code]
    lookup = dict(zip(state_map["rto_name_key"], state_map["org_zone"]))
    out = df.copy()
    keys = out["row_label"].str.strip().str.upper()
    out["org_zone"] = keys.map(lookup).fillna("").replace("", "(unmapped)")
    return out
