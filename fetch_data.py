"""Manual trigger to fetch fresh data from the Vahan public dashboard.

Examples:
    python fetch_data.py --states MH KA --year 2026
    python fetch_data.py --all-states-only
    python fetch_data.py --states MH --no-headless   # watch the browser work
"""

from __future__ import annotations

import argparse
import logging
from datetime import date

from vahan_dashboard import config, jobs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--states", nargs="*", default=None,
        help="State codes to drill into for RTO-wise jobs (default: all 36). "
             f"Valid codes: {', '.join(sorted(config.STATE_CODES))}",
    )
    parser.add_argument("--year", default=str(date.today().year))
    parser.add_argument(
        "--year-type", choices=["calendar", "financial"], default="calendar",
    )
    parser.add_argument(
        "--all-states-only", action="store_true",
        help="Only run the national per-state pivots, skip per-RTO drill-down.",
    )
    parser.add_argument(
        "--per-state-only", action="store_true",
        help="Only run per-RTO drill-down jobs, skip the national per-state pivots.",
    )
    parser.add_argument(
        "--no-headless", action="store_true",
        help="Show the browser window while scraping (useful for debugging).",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if args.states:
        bad = [s for s in args.states if s not in config.STATE_CODES]
        if bad:
            parser.error(f"Unknown state code(s): {bad}")

    def progress(msg: str) -> None:
        print(f"  fetched: {msg}")

    df = jobs.run_jobs(
        states=args.states,
        year=args.year,
        year_type=args.year_type,
        include_all_state=not args.per_state_only,
        include_per_state=not args.all_states_only,
        headless=not args.no_headless,
        progress_cb=progress,
    )
    print(f"\nDone. {len(df)} rows saved to {config.DB_PATH}")


if __name__ == "__main__":
    main()
