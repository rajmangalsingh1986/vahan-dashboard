"""Playwright automation for the Vahan public dashboard reportview page.

The page is a JSF/PrimeFaces app: filters are plain <select> elements that
PrimeFaces enhances visually, but setting their value and firing a "change"
event (which Playwright's select_option does) triggers the same AJAX
partial-postback as clicking through the UI. There is no public JSON API,
so the report table is scraped from the rendered HTML after each postback.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

import pandas as pd
from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from vahan_dashboard import config

logger = logging.getLogger(__name__)

# The site's WAF returns 403 Access Forbidden for any request whose user
# agent contains "HeadlessChrome" (Playwright's default headless UA).
# Overriding it with a normal Chrome UA string is enough to pass while
# still running headless.
_DESKTOP_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
)


@dataclass
class ReportRequest:
    scope: str  # "ALL" or "STATE"
    state_code: str  # config.ALL_STATES or a key of config.STATE_CODES
    y_axis: str
    x_axis: str
    year_type: str = "calendar"
    year: str = None  # defaults to current year via config caller
    unit: str = "actual"
    # Optional Vehicle Category checkbox filter (e.g. "LMV", "LGV") applied
    # on top of y_axis/x_axis via the separate VhCatg checkbox panel -- see
    # config.SELECTORS and scraper.set_vehicle_category_filter. None means
    # no filter (all vehicle categories).
    vehicle_category: str | None = None
    # Optional two-digit month ("01".."12") to drill an annual (Calendar
    # Year) report down to a single month via the separate month drill-down
    # selector -- see scraper.set_month_drilldown. None means the full
    # year/YTD total (the previous default behavior).
    month: str | None = None
    # Optional RTO filter dropdown value (the raw <option value>, e.g. "74"
    # for Kannauj -- NOT the human RTO code like "UP74"; see
    # scraper.list_rto_filter_options). Scopes whatever report is showing
    # down to just that one RTO, same as the State filter scopes down to
    # one state -- confirmed live, cross-checked against Rto x Month Wise's
    # own total for the same RTO/month. None means all RTOs (the previous
    # default behavior).
    rto_filter: str | None = None
    # Optional Fuel checkbox filter -- a key of config.FUEL_GROUPS (e.g.
    # "Petrol"), applied via the separate Fuel checkbox panel (see
    # scraper.set_fuel_filter), analogous to vehicle_category but for fuel
    # groups instead of LMV/LGV. None means no filter (all fuels).
    fuel_filter: str | None = None


class VahanScraper:
    def __init__(self, headless: bool = True, slow_mo: int = 0):
        self._headless = headless
        self._slow_mo = slow_mo
        self._playwright = None
        self._browser = None
        self._page: Page | None = None
        self._current_state = None

    def __enter__(self) -> "VahanScraper":
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=self._headless, slow_mo=self._slow_mo
        )
        context = self._browser.new_context(user_agent=_DESKTOP_CHROME_UA)
        self._page = context.new_page()
        self._page.goto(config.BASE_URL, wait_until="networkidle")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()

    def _select(self, key: str, value: str, settle_ms: int = 300) -> None:
        # PrimeFaces hides the native <select> behind a styled widget, so
        # Playwright's select_option (which requires visibility) times out.
        # Setting .value and dispatching "change" directly triggers the same
        # bound onchange="PrimeFaces.ab(...)" AJAX handler as the real widget.
        # Each filter's own change fires its own postback (e.g. changing
        # State repopulates the RTO list) and updates the shared JSF
        # ViewState token, so we wait for that response before moving on —
        # firing several changes back-to-back without waiting can desync
        # ViewState and cause a later change to be silently dropped.
        try:
            with self._page.expect_response(
                lambda r: "reportview.xhtml" in r.url and r.request.method == "POST",
                timeout=8000,
            ):
                self._page.eval_on_selector(
                    config.SELECTORS[key],
                    "(el, value) => { el.value = value; "
                    "el.dispatchEvent(new Event('change', { bubbles: true })); }",
                    value,
                )
        except PlaywrightTimeoutError:
            pass  # this particular field has no onchange postback; that's fine
        self._page.wait_for_timeout(settle_ms)

        # Assigning a value with no matching <option> is a silent no-op in
        # HTML (the select just keeps its old value) -- catch that here
        # rather than quietly scraping data tagged with the wrong axis.
        actual = self._page.eval_on_selector(config.SELECTORS[key], "el => el.value")
        if actual != value:
            raise ValueError(
                f"Failed to set {key!r} to {value!r} (still {actual!r}) -- "
                "is this a valid option for this dropdown?"
            )

    def set_state(self, state_code: str) -> None:
        if state_code == self._current_state:
            return
        self._select("state", state_code, settle_ms=800)
        self._current_state = state_code

    def set_rto_filter(self, rto_value: str) -> None:
        """Scope whatever report is showing down to one RTO -- the RTO
        filter dropdown's options only repopulate after set_state, so call
        this after set_state. Pass config.ALL_RTO to reset back to "all
        RTOs in this state".
        """
        self._select("rto", rto_value, settle_ms=800)

    def list_rto_filter_options(self) -> list[dict]:
        """Read the RTO filter dropdown's options (call after set_state) as
        [{"rto_name": ..., "filter_value": ...}], skipping the "All ..."
        option. filter_value is the raw <option value> (e.g. "74" for
        Kannauj) needed for set_rto_filter/ReportRequest.rto_filter -- NOT
        the human RTO code (e.g. "UP74") that list_rtos() parses out for
        display purposes.
        """
        options = self._page.eval_on_selector(
            config.SELECTORS["rto"],
            "el => Array.from(el.options).map(o => "
            "({value: o.value, text: o.text.trim()}))",
        )
        rtos = []
        for opt in options:
            if opt["value"] == config.ALL_RTO:
                continue
            name, _, _rest = opt["text"].partition(" - ")
            rtos.append({"rto_name": name.strip(), "filter_value": opt["value"]})
        return rtos

    def set_unit(self, unit: str = "actual") -> None:
        self._select("unit", config.UNIT_VALUES[unit])

    def set_year(self, year_type: str = "calendar", year: str = None) -> None:
        self._select("year_type", config.YEAR_TYPE_VALUES[year_type])
        self._select("year", year)

    def set_axes(self, y_axis: str, x_axis: str) -> None:
        y_value = config.X_AXIS_VALUE_OVERRIDES.get(y_axis, y_axis)
        x_value = config.X_AXIS_VALUE_OVERRIDES.get(x_axis, x_axis)
        self._select("y_axis", y_value)
        self._select("x_axis", x_value)

    def set_vehicle_category_filter(self, codes: list[str]) -> None:
        """Check exactly the given Vehicle Category checkboxes (e.g. ["LMV"])
        -- unchecking every other one -- and click that panel's own Refresh
        button (config.SELECTORS["vehicle_category_refresh_button"], separate
        from the Y-Axis/X-Axis refresh_button). This narrows whatever report
        is currently displayed (e.g. Maker x Fuel) to just those vehicle
        categories; an empty list clears the filter back to "all
        categories". Confirmed live: this is a genuine
        server-side filter, not just a client-side display toggle -- makers
        with zero volume in the checked categories drop out of the result
        entirely.
        """
        desired = set(codes)
        with self._page.expect_response(
            lambda r: "reportview.xhtml" in r.url and r.request.method == "POST"
        ):
            self._page.evaluate(
                """([desired, refreshSelector]) => {
                    document.querySelectorAll('input[name="VhCatg"]').forEach(cb => {
                        const want = desired.includes(cb.value);
                        if (cb.checked !== want) {
                            cb.checked = want;
                            cb.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    });
                    document.querySelector(refreshSelector).click();
                }""",
                [list(desired), config.SELECTORS["vehicle_category_refresh_button"]],
            )
        self._page.wait_for_timeout(500)

    def list_fuel_filter_options(self) -> list[dict]:
        """Read the Fuel checkbox panel's raw label -> checkbox value pairs
        (e.g. {"label": "PETROL", "value": "1"}) -- diagnostic/documentation
        helper for set_fuel_filter, which resolves labels itself and doesn't
        need this called first.
        """
        return self._page.eval_on_selector_all(
            config.SELECTORS["fuel_checkbox"],
            "els => els.map(el => { "
            "const label = document.querySelector(`label[for=\"${el.id}\"]`); "
            "return {value: el.value, label: label ? label.textContent.trim() : ''}; "
            "})",
        )

    def set_fuel_filter(self, labels: list[str]) -> None:
        """Check exactly the Fuel checkboxes matching the given raw labels
        (e.g. config.FUEL_GROUPS["Petrol"] = ["PETROL", "PETROL(E20)"]) --
        unchecking every other one -- and click the Fuel panel's own Refresh
        button (config.SELECTORS["fuel_refresh_button"] -- shared with the
        Vehicle Class checkbox group, but leaving Vehicle Class alone here
        doesn't touch its checked state; separate from both the Y-Axis/
        X-Axis refresh_button and the Vehicle Category one). An empty list
        clears the filter back to "all fuels". Same server-side-filter
        mechanism as set_vehicle_category_filter, confirmed live.
        """
        wanted = {label.strip().upper() for label in labels}
        with self._page.expect_response(
            lambda r: "reportview.xhtml" in r.url and r.request.method == "POST"
        ):
            self._page.evaluate(
                """([wanted, refreshSelector]) => {
                    document.querySelectorAll('input[name="fuel"]').forEach(cb => {
                        const labelEl = document.querySelector(`label[for="${cb.id}"]`);
                        const text = labelEl ? labelEl.textContent.trim().toUpperCase() : '';
                        const want = wanted.includes(text);
                        if (cb.checked !== want) {
                            cb.checked = want;
                            cb.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    });
                    document.querySelector(refreshSelector).click();
                }""",
                [list(wanted), config.SELECTORS["fuel_refresh_button"]],
            )
        self._page.wait_for_timeout(500)

    def list_available_months(self) -> list[str]:
        """Read the month drill-down select's options (after axes/year/state
        and any Vehicle Category filter are already applied and refreshed)
        and return the two-digit months that have data so far this year, in
        order (e.g. ["01", ..., "07"]). Returns [] if the select isn't
        present for this axis combo (some Y/X pairs don't offer it).
        """
        try:
            values = self._page.eval_on_selector(
                config.SELECTORS["month_drilldown"],
                "el => Array.from(el.options).map(o => o.value)",
            )
        except Exception:
            # eval_on_selector throws immediately (not a timeout) when the
            # selector matches nothing -- this axis combo just doesn't offer
            # the month drill-down.
            return []
        return [v[-2:] for v in values if len(v) == 6]

    def set_month_drilldown(self, year: str, month: str | None) -> None:
        """Drill the currently displayed annual report down to a single
        month ("01".."12"), or pass month=None to reset back to the
        full-year/YTD total. Changing this select fires its own AJAX
        postback directly -- unlike the Vehicle Category checkbox panel,
        there's no separate refresh button to click.
        """
        value = year if month is None else f"{year}{month}"
        with self._page.expect_response(
            lambda r: "reportview.xhtml" in r.url and r.request.method == "POST"
        ):
            self._page.eval_on_selector(
                config.SELECTORS["month_drilldown"],
                "(el, value) => { el.value = value; "
                "el.dispatchEvent(new Event('change', { bubbles: true })); }",
                value,
            )
        self._page.wait_for_timeout(500)

    def refresh(self) -> None:
        # The jQuery-UI layout plugin on this page can leave the button
        # geometrically "not visible" to Playwright's actionability checks
        # even though it's a normal clickable element, so click via JS.
        with self._page.expect_response(
            lambda r: "reportview.xhtml" in r.url and r.request.method == "POST"
        ):
            self._page.eval_on_selector(
                config.SELECTORS["refresh_button"], "el => el.click()"
            )
        self._page.wait_for_timeout(500)

    def _has_next_page(self) -> bool:
        return bool(self._page.evaluate(
            "() => { const n = document.querySelector("
            "'.ui-paginator-bottom .ui-paginator-next'); "
            "return !!(n && !n.classList.contains('ui-state-disabled')); }"
        ))

    def _click_next_page(self) -> None:
        with self._page.expect_response(
            lambda r: "reportview.xhtml" in r.url and r.request.method == "POST"
        ):
            self._page.eval_on_selector(
                ".ui-paginator-bottom .ui-paginator-next", "el => el.click()"
            )
        self._page.wait_for_timeout(400)

    def parse_table(self) -> pd.DataFrame:
        """Extract the currently rendered pivot table (single page) as a
        long-format frame with columns: row_label, col_label, value.

        The report table is the only <table> on the page that has a "TOTAL"
        column, which distinguishes it from the filter checkbox tables
        (Vehicle Category / Norms) also present in the DOM. Its header can
        be a 2-level MultiIndex (e.g. ("Fuel", "DIESEL")) — only the last
        level is a meaningful column label, the outer level just repeats
        the X-axis name.
        """
        html = self._page.content()
        tables = pd.read_html(io.StringIO(html))
        # The page renders more than one table with a TOTAL column (there is
        # an empty decoy/template alongside the real one), so pick whichever
        # match actually has rows.
        candidates = []
        for t in tables:
            last_level = [
                str(c[-1] if isinstance(c, tuple) else c).strip().upper()
                for c in t.columns
            ]
            if "TOTAL" in last_level:
                candidates.append(t)
        if not candidates:
            raise RuntimeError("Could not locate the report data table on the page")
        data_table = max(candidates, key=lambda t: t.shape[0])

        df = data_table.copy()
        df.columns = [
            str(c[-1] if isinstance(c, tuple) else c).strip() for c in df.columns
        ]
        drop_cols = [c for c in df.columns if c.upper() in ("S NO", "S.NO", "SNO")]
        df = df.drop(columns=drop_cols, errors="ignore")

        row_label_col = df.columns[0]
        df = df.rename(columns={row_label_col: "row_label"})
        df = df[df["row_label"].notna()]

        value_cols = [c for c in df.columns if c != "row_label"]
        long_df = df.melt(
            id_vars=["row_label"], value_vars=value_cols,
            var_name="col_label", value_name="value",
        )
        long_df["value"] = (
            long_df["value"].astype(str).str.replace(",", "", regex=False)
        )
        long_df["value"] = pd.to_numeric(long_df["value"], errors="coerce").fillna(0)
        return long_df

    def parse_all_pages(self) -> pd.DataFrame:
        """Like parse_table, but walks the PrimeFaces paginator (default 25
        rows/page) to collect every row across all pages.
        """
        pages = [self.parse_table()]
        while self._has_next_page():
            self._click_next_page()
            pages.append(self.parse_table())
        return pd.concat(pages, ignore_index=True)

    def list_rtos(self, state_code: str) -> list[dict]:
        """Read the RTO dropdown's options for a state directly -- no report
        fetch needed. Each option's text is "{NAME} - {CODE}( {OPEN_DATE} )",
        e.g. "AKLUJ - MH45( 03-APR-2017 )"; the "All ..." option (value -1)
        is skipped.
        """
        self.set_state(state_code)
        options = self._page.eval_on_selector(
            config.SELECTORS["rto"],
            "el => Array.from(el.options).map(o => "
            "({value: o.value, text: o.text.trim()}))",
        )
        rtos = []
        for opt in options:
            if opt["value"] == config.ALL_RTO:
                continue
            # Split off the trailing "( OPEN_DATE )" at the LAST "(" -- some
            # RTO names themselves contain a parenthesised qualifier earlier
            # in the string, e.g. "MUMBAI (CENTRAL) - MH1( 15-DEC-2016 )".
            main, _, _date = opt["text"].rpartition("(")
            name, sep, code = main.rpartition(" - ")
            if not sep:
                name, code = main, opt["value"]
            rtos.append({
                "rto_code": code.strip(),
                "rto_name": name.strip(),
            })
        return rtos

    def fetch(self, req: ReportRequest) -> pd.DataFrame:
        self.set_unit(req.unit)
        self.set_state(req.state_code)
        # RTO filter goes right after State (it's the same kind of
        # scope-narrowing filter, just one level down) and before
        # year/axes/refresh -- confirmed empirically, cross-checked against
        # Rto x Month Wise's own total for the same RTO/month.
        if req.rto_filter:
            self.set_rto_filter(req.rto_filter)
        self.set_year(req.year_type, req.year)
        self.set_axes(req.y_axis, req.x_axis)
        self.refresh()
        # Month drill-down MUST be applied before the Vehicle Category
        # filter, not after -- confirmed empirically: applying the filter
        # first and then drilling down to a month silently discards the
        # filter server-side (the resulting table is the FULL unfiltered
        # total for that month, not the filtered one), even though the
        # checkbox itself still shows "checked" in the DOM afterward. Only
        # the LAST of the two controls' own AJAX refresh actually renders
        # the table both narrowed the way you'd expect.
        if req.month:
            self.set_month_drilldown(req.year, req.month)
        if req.vehicle_category:
            self.set_vehicle_category_filter([req.vehicle_category])
        if req.fuel_filter:
            self.set_fuel_filter(config.FUEL_GROUPS[req.fuel_filter])
        df = self.parse_all_pages()
        if req.fuel_filter:
            # Reset immediately so this filter never leaks into the next,
            # unrelated fetch() call on this same page/session.
            self.set_fuel_filter([])
        if req.vehicle_category:
            # Reset immediately so this filter never leaks into the next,
            # unrelated fetch() call on this same page/session.
            self.set_vehicle_category_filter([])
        if req.month:
            # Reset immediately so this drill-down never leaks into the
            # next, unrelated fetch() call on this same page/session.
            self.set_month_drilldown(req.year, None)
        if req.rto_filter:
            # Reset immediately so this RTO scope never leaks into the
            # next, unrelated fetch() call on this same page/session.
            self.set_rto_filter(config.ALL_RTO)
        df["scope"] = req.scope
        df["state_code"] = req.state_code
        df["state_name"] = config.STATE_CODES.get(req.state_code, "ALL")
        df["y_axis"] = req.y_axis
        df["x_axis"] = req.x_axis
        df["year_type"] = req.year_type
        df["year"] = req.year
        df["vehicle_category"] = req.vehicle_category or ""
        df["fuel_filter"] = req.fuel_filter or ""
        df["month"] = (
            config.MONTH_ORDER[int(req.month) - 1] if req.month else ""
        )
        return df
