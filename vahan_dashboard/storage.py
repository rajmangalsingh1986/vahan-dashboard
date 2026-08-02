"""SQLite persistence for scraped Vahan report rows."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone

import pandas as pd

from vahan_dashboard import config

TABLE = "report_rows"

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    state_code TEXT NOT NULL,
    state_name TEXT NOT NULL,
    y_axis TEXT NOT NULL,
    x_axis TEXT NOT NULL,
    year_type TEXT NOT NULL,
    year TEXT NOT NULL,
    row_label TEXT NOT NULL,
    col_label TEXT NOT NULL,
    value REAL NOT NULL,
    fetched_at TEXT NOT NULL,
    vehicle_category TEXT NOT NULL DEFAULT '',
    month TEXT NOT NULL DEFAULT '',
    rto TEXT NOT NULL DEFAULT '',
    fuel_filter TEXT NOT NULL DEFAULT ''
);
"""

_INDEX = f"""
CREATE INDEX IF NOT EXISTS idx_{TABLE}_lookup
ON {TABLE} (scope, state_code, y_axis, x_axis, year, vehicle_category, month, rto, fuel_filter);
"""


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
    return sqlite3.connect(config.DB_PATH)


def _migrate(conn: sqlite3.Connection) -> None:
    # vehicle_category/month/rto were added after the table already existed
    # for some users -- CREATE TABLE IF NOT EXISTS won't add columns to an
    # existing table, so patch them in by hand.
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({TABLE})")}
    if "vehicle_category" not in cols:
        conn.execute(
            f"ALTER TABLE {TABLE} ADD COLUMN vehicle_category TEXT NOT NULL DEFAULT ''"
        )
    if "month" not in cols:
        conn.execute(
            f"ALTER TABLE {TABLE} ADD COLUMN month TEXT NOT NULL DEFAULT ''"
        )
    if "rto" not in cols:
        conn.execute(
            f"ALTER TABLE {TABLE} ADD COLUMN rto TEXT NOT NULL DEFAULT ''"
        )
    if "fuel_filter" not in cols:
        conn.execute(
            f"ALTER TABLE {TABLE} ADD COLUMN fuel_filter TEXT NOT NULL DEFAULT ''"
        )


def init_db() -> None:
    with _connect() as conn:
        conn.execute(_SCHEMA)
        _migrate(conn)
        conn.execute(_INDEX)


def save_records(df: pd.DataFrame) -> int:
    """Append fetched rows, replacing any prior rows for the same
    (scope, state_code, y_axis, x_axis, year_type, year, vehicle_category,
    month, rto, fuel_filter) combination so re-running a job doesn't
    accumulate duplicates.
    """
    init_db()
    df = df.copy()
    df["fetched_at"] = datetime.now(timezone.utc).isoformat()
    for col in ("vehicle_category", "month", "rto", "fuel_filter"):
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].fillna("")

    with _connect() as conn:
        keys = df[
            ["scope", "state_code", "y_axis", "x_axis", "year_type", "year",
             "vehicle_category", "month", "rto", "fuel_filter"]
        ].drop_duplicates()
        for _, k in keys.iterrows():
            conn.execute(
                f"""DELETE FROM {TABLE} WHERE scope=? AND state_code=? AND
                    y_axis=? AND x_axis=? AND year_type=? AND year=? AND
                    vehicle_category=? AND month=? AND rto=? AND fuel_filter=?""",
                tuple(k),
            )
        df.to_sql(TABLE, conn, if_exists="append", index=False)
    return len(df)


def load_records(
    scope: str | None = None,
    state_code: str | None = None,
    y_axis: str | None = None,
    x_axis: str | None = None,
    year: str | None = None,
    vehicle_category: str | None = None,
    month: str | None = None,
    rto: str | None = None,
    fuel_filter: str | None = None,
) -> pd.DataFrame:
    init_db()
    clauses, params = [], []
    for col, val in (
        ("scope", scope),
        ("state_code", state_code),
        ("y_axis", y_axis),
        ("x_axis", x_axis),
        ("year", year),
        ("vehicle_category", vehicle_category),
        ("month", month),
        ("rto", rto),
        ("fuel_filter", fuel_filter),
    ):
        if val is not None:
            clauses.append(f"{col} = ?")
            params.append(val)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect() as conn:
        return pd.read_sql(f"SELECT * FROM {TABLE} {where}", conn, params=params)


def available_reports() -> pd.DataFrame:
    """Distinct (scope, state, y_axis, x_axis, year) combos currently stored,
    with row counts and last-fetch timestamps, to drive dashboard pickers.
    """
    init_db()
    with _connect() as conn:
        return pd.read_sql(
            f"""SELECT scope, state_code, state_name, y_axis, x_axis, year_type,
                       year, COUNT(*) AS rows, MAX(fetched_at) AS fetched_at
                FROM {TABLE}
                GROUP BY scope, state_code, y_axis, x_axis, year_type, year
                ORDER BY state_name, y_axis, x_axis""",
            conn,
        )
