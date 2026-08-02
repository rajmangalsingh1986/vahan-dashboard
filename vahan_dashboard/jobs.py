"""Default report jobs and the orchestrator that runs them against the scraper.

The Vahan dashboard only ever shows a 2-D pivot (one Y-axis, one X-axis) at
a time, so "state-wise, RTO-wise, fuel-wise, vehicle-category-wise,
maker-wise, month-wise" data is assembled from several such pivots rather
than one flat table:

- National, per state totals: Y=State, X={Fuel, Vehicle Category, Month Wise}
- National, per segment/maker monthly trend (for growth calcs):
  Y=Vehicle Category, Y=Maker, both x Month Wise, at state=ALL
- National, maker x segment/fuel annual totals (for the segment/fuel
  filtered maker views, which can't include a month dimension -- see
  app.py): Y=Maker X={Vehicle Category, Fuel} at state=ALL
- National, segment-scoped maker monthly trend (for the redesigned
  monthly TIV/M&M/Market-share table): Y=Maker X=Month Wise, filtered to
  LMV/LGV via the VhCatg checkbox, at state=ALL
- National, segment x fuel annual totals (so Fuel Overview can be
  filtered by the Personal/Commercial segment selector): Y=Vehicle
  Category X=Fuel at state=ALL
- Per state, per RTO breakdowns: Y=Rto, X={Vehicle Category, Month Wise}
  (selecting a specific state is what makes "Rto" available as a Y-axis
  option in the first place, so this doubles as the RTO-wise data).
- Per state, per Maker breakdowns: Y=Maker, X={Fuel, Vehicle Category, Month Wise}
- Per state, per segment monthly trend: Y=Vehicle Category X=Month Wise
- Per state, segment x fuel annual totals: Y=Vehicle Category X=Fuel

Each combination is stored as its own tagged set of rows in SQLite; the
dashboard filters/joins across them by (scope, state, y_axis, x_axis, year).

Any job whose X-axis is "Month Wise" is fetched for both the requested year
and the year before it, so the dashboard can compute month-over-month and
year-over-year growth (MoM needs the previous month, which for January
means December of the prior year; YoY needs the same month a year back).
Y=Maker x X=Vehicle Category is also fetched for both years, for YoY
market-share growth (there's no month dimension in this job, so no MoM
there -- see growth.annual_segment_share). Other non-monthly jobs (annual
Fuel breakdowns) are only fetched for the requested year, to keep a full
run's scrape time reasonable.
"""

from __future__ import annotations

import logging

import pandas as pd

from vahan_dashboard import config, growth, storage
from vahan_dashboard.scraper import ReportRequest, VahanScraper

logger = logging.getLogger(__name__)

# Jobs to fetch a current-month + prior-month snapshot for, via the month
# drill-down selector (see scraper.set_month_drilldown), so the dashboard
# can compute TRUE month-over-month market share for jobs that otherwise
# have no month dimension at all: Maker x Vehicle Category (segment share +
# M&M metric), Maker x Fuel filtered to LMV/LGV (Fuel-wise Maker Watchlist),
# and Vehicle Category x Fuel (Fuel Overview). See _fetch_mom_pair.
MOM_JOB_SPECS = [
    {"y_axis": "Maker", "x_axis": "Vehicle Category", "vehicle_category": None},
    {"y_axis": "Maker", "x_axis": "Fuel", "vehicle_category": "LMV"},
    {"y_axis": "Maker", "x_axis": "Fuel", "vehicle_category": "LGV"},
    {"y_axis": "Vehicle Category", "x_axis": "Fuel", "vehicle_category": None},
]

# Maker x Fuel, filtered to just LMV (Personal) or LGV (Commercial) via the
# VhCatg checkbox panel (see scraper.set_vehicle_category_filter) -- lets the
# Fuel-wise Maker Watchlist compute a TRUE segment-scoped market share
# (matched maker's volume / all makers' volume, both within that vehicle
# category only), instead of sharing against the whole national market
# (which includes two-wheelers and is dominated by makers not on either
# watchlist).
SEGMENT_MAKER_FUEL_JOBS = [
    {"y_axis": "Maker", "x_axis": "Fuel", "vehicle_category": "LMV"},
    {"y_axis": "Maker", "x_axis": "Fuel", "vehicle_category": "LGV"},
]

# Maker x Month Wise, filtered to just LMV (Personal) or LGV (Commercial) via
# the VhCatg checkbox panel -- the baseline data behind the redesigned
# monthly TIV/M&M/Market-share table (see growth.segment_month_table),
# "Fuel = All" default. This is distinct from the plain (unfiltered)
# Maker x Month Wise job below, which mixes every vehicle category together
# and can't answer "what was M&M's Personal-segment volume in March" on its
# own. Fuel-specific variants of this same job are NOT fetched here (that
# would be ~28 more fetches per scope) -- see
# jobs.fetch_fuel_scoped_month_data for the separate, opt-in fetch.
SEGMENT_MAKER_MONTH_JOBS = [
    {"y_axis": "Maker", "x_axis": "Month Wise", "vehicle_category": "LMV"},
    {"y_axis": "Maker", "x_axis": "Month Wise", "vehicle_category": "LGV"},
]

ALL_STATE_JOBS = [
    {"y_axis": "State", "x_axis": "Fuel"},
    {"y_axis": "State", "x_axis": "Vehicle Category"},
    {"y_axis": "State", "x_axis": "Month Wise"},
    {"y_axis": "Vehicle Category", "x_axis": "Month Wise"},  # national segment trend
    {"y_axis": "Maker", "x_axis": "Month Wise"},              # national maker trend
    {"y_axis": "Maker", "x_axis": "Vehicle Category"},        # national maker x segment (annual)
    {"y_axis": "Maker", "x_axis": "Fuel"},                    # national maker x fuel (annual)
    {"y_axis": "Vehicle Category", "x_axis": "Fuel"},         # national segment x fuel (annual)
] + SEGMENT_MAKER_FUEL_JOBS + SEGMENT_MAKER_MONTH_JOBS

# "Maker" and "Rto" are only ever offered as Y-axis choices on this site,
# never as X-axis choices, so Rto-wise and Maker-wise breakdowns can't be
# combined into a single table; each gets its own job set, scoped to a
# state via the State filter either way.
PER_STATE_RTO_JOBS = [
    {"y_axis": "Rto", "x_axis": "Vehicle Category"},
    {"y_axis": "Rto", "x_axis": "Month Wise"},
]

PER_STATE_MAKER_JOBS = [
    {"y_axis": "Maker", "x_axis": "Fuel"},
    {"y_axis": "Maker", "x_axis": "Vehicle Category"},
    {"y_axis": "Maker", "x_axis": "Month Wise"},
] + SEGMENT_MAKER_FUEL_JOBS + SEGMENT_MAKER_MONTH_JOBS

PER_STATE_SEGMENT_JOBS = [
    {"y_axis": "Vehicle Category", "x_axis": "Month Wise"},  # per-state segment trend
    {"y_axis": "Vehicle Category", "x_axis": "Fuel"},          # per-state segment x fuel (annual)
]

PER_STATE_JOBS = PER_STATE_RTO_JOBS + PER_STATE_MAKER_JOBS + PER_STATE_SEGMENT_JOBS


_DUAL_YEAR_ANNUAL_JOBS = {
    ("Maker", "Vehicle Category"),
    ("Maker", "Fuel"),
    ("Vehicle Category", "Fuel"),
}


def _years_for_job(job: dict, year: str) -> list[str]:
    if job["x_axis"] == "Month Wise":
        return [year, str(int(year) - 1)]
    if (job["y_axis"], job["x_axis"]) in _DUAL_YEAR_ANNUAL_JOBS:
        # Doubled so the dashboard can show YoY market-share growth (there's
        # no month dimension here, so no MoM -- see growth.annual_segment_share).
        return [year, str(int(year) - 1)]
    return [year]


def _fetch_mom_pair(
    scraper: VahanScraper, scope: str, state_code: str, year: str, year_type: str,
    y_axis: str, x_axis: str, vehicle_category: str | None,
) -> list[pd.DataFrame]:
    """Discover the latest month with data (via the month drill-down
    selector) for this axis combo and fetch it plus the month before it.
    Returns [] if the selector isn't available for this combo or no month
    has data yet -- callers should treat that as "MoM not available", not
    an error.
    """
    scraper.set_unit("actual")
    scraper.set_state(state_code)
    scraper.set_year(year_type, year)
    scraper.set_axes(y_axis, x_axis)
    scraper.refresh()
    if vehicle_category:
        scraper.set_vehicle_category_filter([vehicle_category])
    months = scraper.list_available_months()
    if vehicle_category:
        scraper.set_vehicle_category_filter([])
    if not months:
        return []

    latest_month_2d = months[-1]
    latest_month_abbr = config.MONTH_ORDER[int(latest_month_2d) - 1]
    prior_year, prior_month_abbr = growth.prior_month(year, latest_month_abbr)
    prior_month_2d = f"{config.MONTH_ORDER.index(prior_month_abbr) + 1:02d}"

    frames = []
    for yr, mo in ((year, latest_month_2d), (prior_year, prior_month_2d)):
        req = ReportRequest(
            scope=scope, state_code=state_code, y_axis=y_axis, x_axis=x_axis,
            year_type=year_type, year=yr, vehicle_category=vehicle_category,
            month=mo,
        )
        frames.append(scraper.fetch(req))
    return frames


def fetch_mom_data(
    scraper: VahanScraper, scope: str, state_code: str, year: str,
    year_type: str = "calendar", progress_cb=None,
) -> list[pd.DataFrame]:
    """Run MOM_JOB_SPECS for one scope, collecting current+prior month
    snapshots for each. Errors on one spec don't abort the others.
    """
    frames = []
    for spec in MOM_JOB_SPECS:
        try:
            frames.extend(_fetch_mom_pair(
                scraper, scope, state_code, year, year_type,
                spec["y_axis"], spec["x_axis"], spec["vehicle_category"],
            ))
        except Exception:
            logger.exception(
                "Failed fetching MoM snapshot %s for %s/%s, skipping",
                spec, scope, state_code,
            )
        if progress_cb:
            progress_cb(
                f"{state_code}: {spec['y_axis']} x {spec['x_axis']} "
                f"(MoM{' ' + spec['vehicle_category'] if spec['vehicle_category'] else ''})"
            )
    return frames


def fetch_fuel_scoped_month_data(
    scraper: VahanScraper, scope: str, state_code: str, year: str,
    year_type: str = "calendar", progress_cb=None,
) -> list[pd.DataFrame]:
    """Optional, separate fetch (like fetch_up_rto_maker_data below) for
    Maker x Month Wise scoped to BOTH a segment (LMV/LGV, via the VhCatg
    checkbox) AND a specific fuel group (via the Fuel checkbox panel --
    see scraper.set_fuel_filter), for every config.FUEL_GROUPS entry, both
    years. This is what lets the redesigned monthly table's Fuel selector
    show anything other than "All" (see SEGMENT_MAKER_MONTH_JOBS for the
    "All fuels" baseline, which IS part of the regular run_jobs() fetch).

    NOT part of run_jobs()'s regular fetch on purpose: this is 2 segments x
    len(config.FUEL_GROUPS) fuel groups x 2 years = ~28 extra fetches for
    this one scope alone, which would meaningfully slow down every regular
    refresh for a feature most sessions won't touch. Call this directly
    (see README's Deployment/data-refresh section) only when a
    fuel-specific monthly view is actually needed for a given scope; until
    then the dashboard shows a plain "no fuel-filtered data yet" message
    for any Fuel choice other than "All" (see app.py).

    Tags each fetched frame's rows with vehicle_category=<LMV/LGV> and
    fuel_filter=<group name> (both handled inside scraper.fetch via
    ReportRequest) so they never collide with the unfiltered
    SEGMENT_MAKER_MONTH_JOBS baseline already in storage.
    """
    frames = []
    for segment_code in ("LMV", "LGV"):
        for fuel_group in config.FUEL_GROUPS:
            for yr in (year, str(int(year) - 1)):
                req = ReportRequest(
                    scope=scope, state_code=state_code,
                    y_axis="Maker", x_axis="Month Wise",
                    year_type=year_type, year=yr,
                    vehicle_category=segment_code, fuel_filter=fuel_group,
                )
                try:
                    frames.append(scraper.fetch(req))
                except Exception:
                    logger.exception(
                        "Failed fetching fuel-scoped month data %s/%s/%s/%s/%s, skipping",
                        scope, state_code, segment_code, fuel_group, yr,
                    )
                if progress_cb:
                    progress_cb(
                        f"{state_code}: Maker x Month Wise "
                        f"({segment_code}, {fuel_group}, {yr})"
                    )
    return frames


def _norm_rto(name: str) -> str:
    return name.strip().upper()


def fetch_up_rto_maker_data(
    scraper: VahanScraper, rto_names: list[str],
    latest_year: str, latest_month: str, year_type: str = "calendar",
    progress_cb=None,
) -> list[pd.DataFrame]:
    """For each RTO name (Uttar Pradesh only -- the only state with a dealer
    mapping so far, see dealer_mapping.py), fetch Maker x Vehicle Category
    scoped to just that RTO via the RTO filter dropdown (see
    scraper.set_rto_filter -- confirmed live, cross-checked against Rto x
    Month Wise's own total for the same RTO/month) at three month
    drill-down snapshots: the latest reported month, the month before it,
    and the same month a year ago. That's the minimum needed for MoM and
    YoY on any maker's volume/share within an RTO, and -- rolled up via
    dealer_mapping.apply_dealer_mapping -- within a dealership.

    latest_year/latest_month are taken as given rather than rediscovered
    per RTO (Vahan updates all RTOs' data together, so re-checking 76 times
    would just triple the fetch count for no benefit) -- pass whatever the
    dashboard's other monthly data already shows as the latest reported
    month for this state.

    Tags each fetched frame's rows with the RTO name (df["rto"]) so they
    don't collide with the state-wide (unfiltered) Maker x Vehicle Category
    data already in storage.
    """
    scraper.set_unit("actual")
    scraper.set_state("UP")
    rto_lookup = {
        _norm_rto(o["rto_name"]): o["filter_value"]
        for o in scraper.list_rto_filter_options()
    }

    prior_year, prior_month_abbr = growth.prior_month(latest_year, latest_month)
    yoy_year = str(int(latest_year) - 1)
    latest_month_2d = f"{config.MONTH_ORDER.index(latest_month.upper()) + 1:02d}"
    prior_month_2d = f"{config.MONTH_ORDER.index(prior_month_abbr) + 1:02d}"
    snapshots = [
        (latest_year, latest_month_2d),
        (prior_year, prior_month_2d),
        (yoy_year, latest_month_2d),
    ]

    frames = []
    for rto_name in rto_names:
        filter_value = rto_lookup.get(_norm_rto(rto_name))
        if filter_value is None:
            logger.warning(
                "RTO %r not found in Vahan's UP RTO filter options, skipping", rto_name,
            )
            continue
        for yr, mo in snapshots:
            req = ReportRequest(
                scope="STATE", state_code="UP", y_axis="Maker", x_axis="Vehicle Category",
                year_type=year_type, year=yr, rto_filter=filter_value, month=mo,
            )
            try:
                df = scraper.fetch(req)
                df["rto"] = rto_name
                frames.append(df)
            except Exception:
                logger.exception(
                    "Failed fetching UP RTO=%s year=%s month=%s, skipping", rto_name, yr, mo,
                )
        if progress_cb:
            progress_cb(f"UP/{rto_name}: Maker x Vehicle Category (3 month snapshots)")
    return frames


def run_jobs(
    states: list[str] | None = None,
    year: str = "2026",
    year_type: str = "calendar",
    include_all_state: bool = True,
    include_per_state: bool = True,
    headless: bool = True,
    progress_cb=None,
) -> pd.DataFrame:
    """Run the default job set and persist results to SQLite.

    states: list of state codes to drill into for per-state jobs; None means
    all 36 states in config.STATE_CODES.
    Returns the combined DataFrame of everything fetched in this run.
    """
    states = states or list(config.STATE_CODES.keys())
    frames = []

    with VahanScraper(headless=headless) as scraper:
        if include_all_state:
            for job in ALL_STATE_JOBS:
                for yr in _years_for_job(job, year):
                    req = ReportRequest(
                        scope="ALL",
                        state_code=config.ALL_STATES,
                        y_axis=job["y_axis"],
                        x_axis=job["x_axis"],
                        year_type=year_type,
                        year=yr,
                        vehicle_category=job.get("vehicle_category"),
                    )
                    logger.info("Fetching ALL-state job %s year=%s", job, yr)
                    try:
                        df = scraper.fetch(req)
                        frames.append(df)
                    except Exception:
                        logger.exception(
                            "Failed fetching ALL-state / %s / %s, skipping", job, yr
                        )
                    if progress_cb:
                        progress_cb(
                            f"ALL states: {job['y_axis']} x {job['x_axis']} ({yr})"
                        )
            frames.extend(fetch_mom_data(
                scraper, "ALL", config.ALL_STATES, year, year_type, progress_cb,
            ))

        if include_per_state:
            for state_code in states:
                for job in PER_STATE_JOBS:
                    for yr in _years_for_job(job, year):
                        req = ReportRequest(
                            scope="STATE",
                            state_code=state_code,
                            y_axis=job["y_axis"],
                            x_axis=job["x_axis"],
                            year_type=year_type,
                            year=yr,
                            vehicle_category=job.get("vehicle_category"),
                        )
                        logger.info("Fetching %s job %s year=%s", state_code, job, yr)
                        try:
                            df = scraper.fetch(req)
                            frames.append(df)
                        except Exception:
                            logger.exception(
                                "Failed fetching %s / %s / %s, skipping",
                                state_code, job, yr,
                            )
                        if progress_cb:
                            progress_cb(
                                f"{config.STATE_CODES[state_code]}: "
                                f"{job['y_axis']} x {job['x_axis']} ({yr})"
                            )
                frames.extend(fetch_mom_data(
                    scraper, "STATE", state_code, year, year_type, progress_cb,
                ))

    combined = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not combined.empty:
        storage.save_records(combined)
    return combined
