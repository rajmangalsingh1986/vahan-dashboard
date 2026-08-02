"""Constants describing the Vahan public dashboard's JSF/PrimeFaces form.

These element ids/values were captured by inspecting the live page at
https://vahan.parivahan.gov.in/vahan4dashboard/vahan/view/reportview.xhtml
on 2026-08-02 (re-captured after a fetch failed with "Failed to find element
matching selector #j_idt30_input" -- the site's PrimeFaces auto-generated ids
had shifted since the previous 2026-07-31 capture, e.g. j_idt30 -> j_idt27,
j_idt41 -> j_idt36, j_idt72/78/86 -> j_idt66/71/79). PrimeFaces auto-generates
ids like ``j_idt41`` from the page template for any component WITHOUT an
explicit id in the template, so these can silently shift whenever the
government site's page layout changes at all (even unrelated to this form) --
if a fetch ever fails with "Failed to find element matching selector
#j_idtNN...", re-capture ALL j_idt-prefixed entries below by opening the
page, opening devtools, and re-inspecting the relevant <select>/<button>
elements (selectors using semantic ids like ``yaxisVar_input`` or
``selectedRto_input`` are stable and don't need re-capturing).
"""

BASE_URL = "https://vahan.parivahan.gov.in/vahan4dashboard/vahan/view/reportview.xhtml"

# CSS selectors for the underlying native <select> elements that PrimeFaces
# enhances into styled dropdowns. Setting .value + dispatching a "change"
# event (or Playwright's select_option, which does the same) triggers the
# same AJAX partial-postback the UI itself uses.
SELECTORS = {
    "unit": "#j_idt27_input",           # In Thousand / Lakh / Crore / Actual Value
    "state": "#j_idt36_input",          # State filter
    "rto": "#selectedRto_input",        # RTO filter, options repopulate after state changes
    "y_axis": "#yaxisVar_input",
    "x_axis": "#xaxisVar_input",
    "year_type": "#selectedYearType_input",
    "year": "#selectedYear_input",
    # NOTE: there are 3 "Refresh" buttons on this page (j_idt66/j_idt71/j_idt79).
    # j_idt66 lives in the same "reportDsBg" container as yaxisVar/xaxisVar and
    # applies THOSE dropdowns. j_idt71/j_idt79 belong to a separate
    # collapsible "filterLayout" sidebar (toggled open via
    # .ui-layout-toggler-west) holding FOUR checkbox groups stacked
    # top-to-bottom: Vehicle Category (name="VhCatg") and Norms
    # (name="norms") share j_idt71; Fuel (name="fuel") and Vehicle Class
    # (name="VhClass") share j_idt79 -- confirmed by each checkbox group's
    # on-screen vertical position relative to the two buttons, not by name
    # (the pairing is NOT one-to-one per group; ignore the button ids'
    # numeric order and re-verify by position if this ever needs
    # re-capturing). These apply as an ADDITIONAL filter on top of whatever
    # Y/X axes are selected, e.g. Y=Maker, X=Fuel, Vehicle Category
    # checkbox=LIGHT MOTOR VEHICLE narrows the Maker x Fuel table to just
    # LMV registrations. Confirmed live: checking LMV and refreshing drops
    # every maker with zero LMV volume from the result set. This is the
    # mechanism used to get a true segment-scoped Maker x Fuel breakdown
    # (see jobs.SEGMENT_MAKER_FUEL_JOBS / scraper.set_vehicle_category_filter)
    # and, via the Fuel group + j_idt79, a fuel-scoped Maker x Month Wise
    # breakdown (see scraper.set_fuel_filter).
    "refresh_button": "#j_idt66",
    "vehicle_category_checkbox": "input[name='VhCatg'][value='{code}']",
    "vehicle_category_refresh_button": "#j_idt71",
    # Fuel checkbox values are opaque numeric codes (not the raw label
    # itself, unlike VhCatg's LMV/LGV/etc) -- set_fuel_filter resolves
    # config.FUEL_GROUPS' raw label lists to checkbox values by reading
    # each checkbox's associated <label> text at runtime instead of
    # hardcoding a label->value map here, so it doesn't drift if Vahan ever
    # renumbers these too.
    "fuel_checkbox": "input[name='fuel']",
    "fuel_refresh_button": "#j_idt79",
    # A third, independent control: next to the report title on any annual
    # (Calendar Year) 2-D pivot there's a drill-down select offering the
    # bare year (full-year/YTD total) plus one option per month that has
    # data so far ("YYYYMM"). Selecting a month narrows the SAME table to
    # just that month -- confirmed live for Maker x Fuel, Maker x Vehicle
    # Category, and Vehicle Category x Fuel. Its id is stable across those
    # axis combos ("groupingTable:selectMonth_input"); changing it fires its
    # own AJAX postback directly (no separate refresh button, unlike the
    # Vehicle Category checkbox panel). This is what makes month-over-month
    # market share possible for jobs that would otherwise have no month
    # dimension at all -- see scraper.set_month_drilldown /
    # scraper.list_available_months.
    "month_drilldown": "#groupingTable\\:selectMonth_input",
    "table_panel": "#tablePnl",
}

UNIT_VALUES = {
    "thousand": "T",
    "lakh": "L",
    "crore": "C",
    "actual": "A",
}

YEAR_TYPE_VALUES = {
    "financial": "F",
    "calendar": "C",
}

# Y-Axis options when State filter == ALL_STATES ("-1"). "Rto" is not
# offered in this scope.
Y_AXIS_OPTIONS_ALL_STATE = [
    "Vehicle Category",
    "Vehicle Class",
    "Norms",
    "Fuel",
    "Maker",
    "State",
]

# Y-Axis options once a specific state is selected: "Rto" replaces "State".
Y_AXIS_OPTIONS_SINGLE_STATE = [
    "Vehicle Category",
    "Vehicle Class",
    "Norms",
    "Fuel",
    "Maker",
    "Rto",
]

X_AXIS_OPTIONS = [
    "Vehicle Category",
    "Norms",
    "Fuel",
    "Vehicle Category Group",  # value attr is "VCG"; produces a nested/grouped
                                 # header the simple table parser does not handle
    "Financial Year",
    "Calendar Year",
    "Month Wise",
]

X_AXIS_VALUE_OVERRIDES = {
    "Vehicle Category Group": "VCG",
}

ALL_STATES = "-1"
ALL_RTO = "-1"

# code -> display name, as listed in the State filter dropdown.
STATE_CODES = {
    "AN": "Andaman & Nicobar Island",
    "AP": "Andhra Pradesh",
    "AR": "Arunachal Pradesh",
    "AS": "Assam",
    "BR": "Bihar",
    "CG": "Chhattisgarh",
    "CH": "Chandigarh",
    "DD": "UT of DNH and DD",
    "DL": "Delhi",
    "GA": "Goa",
    "GJ": "Gujarat",
    "HP": "Himachal Pradesh",
    "HR": "Haryana",
    "JH": "Jharkhand",
    "JK": "Jammu and Kashmir",
    "KA": "Karnataka",
    "KL": "Kerala",
    "LA": "Ladakh",
    "LD": "Lakshadweep",
    "MH": "Maharashtra",
    "ML": "Meghalaya",
    "MN": "Manipur",
    "MP": "Madhya Pradesh",
    "MZ": "Mizoram",
    "NL": "Nagaland",
    "OR": "Odisha",
    "PB": "Punjab",
    "PY": "Puducherry",
    "RJ": "Rajasthan",
    "SK": "Sikkim",
    "TG": "Telangana",
    "TN": "Tamil Nadu",
    "TR": "Tripura",
    "UK": "Uttarakhand",
    "UP": "Uttar Pradesh",
    "WB": "West Bengal",
}

DB_PATH = "data/vahan.db"

# Scopes pinned to the top of the dashboard, shown together rather than via
# a one-at-a-time picker. Add/remove (label, scope, state_code) tuples here
# as the set of states you care about changes.
PINNED_SCOPES = [
    ("All India", "ALL", ALL_STATES),
    ("Uttar Pradesh", "STATE", "UP"),
]

# Your organization's own RTO -> zone/territory mapping. Generate a starting
# point with `python build_rto_mapping_template.py` (writes
# data/rto_mapping_template.csv), fill in the org_zone column, and save your
# copy at this path (kept separate from the template so re-running the
# generator never overwrites your edits).
RTO_MAPPING_PATH = "data/rto_mapping.csv"

# Uttar Pradesh's RTO -> Sub-State / District / Dealership territory
# mapping (dealer_mapping.py), transcribed from the organization's own
# dealership sheet. UP-specific -- unlike RTO_MAPPING_PATH's single
# org_zone label, this carries three attributes and is only filled in for
# UP's 76 RTOs so far.
UP_DEALER_MAPPING_PATH = "data/up_rto_dealer_mapping.csv"

# Segment definitions requested by the user: Personal -> Light Motor Vehicle,
# Commercial -> Light Goods Vehicle. The Vahan site represents this category
# two different ways depending on which axis it's on: as a row label when
# Y-axis="Vehicle Category" (full name, e.g. "LIGHT MOTOR VEHICLE") and as a
# column code when X-axis="Vehicle Category" (abbreviation, e.g. "LMV").
# Both are recorded here so either kind of stored row can be matched.
SEGMENTS = {
    "Personal": {"row_label": "LIGHT MOTOR VEHICLE", "col_code": "LMV"},
    "Commercial": {"row_label": "LIGHT GOODS VEHICLE", "col_code": "LGV"},
}

# Vahan's "Vehicle Category" scheme (LMV/LGV/MMV/HGV/etc, a weight-class
# grouping) has no separate bucket for agricultural tractors -- they get
# folded into LMV. Verified directly against the site: Y=Vehicle Class
# shows a distinct "AGRICULTURAL TRACTOR" row (620,472 nationally in
# 2026, plus smaller PULLER TRACTOR / TRACTOR (COMMERCIAL) /
# TRACTOR-TROLLEY(COMMERCIAL) rows) -- about 17% of the national LMV
# total. Since the maker-level data (Y=Maker, X=Vehicle Category) DOES
# let us identify which maker entities are tractor businesses, these
# keywords exclude them from the Maker Watchlist (both the per-maker
# count and the total-market denominator, for both segments). This list
# was built by scanning real Maker x Vehicle Category data for entities
# with large LMV values that are clearly tractor/farm-equipment makers
# (Mahindra's Tractor/Swaraj divisions, Sonalika, TAFE, Escorts Kubota,
# John Deere, Eicher Tractors, CNH Industrial) plus generic patterns that
# catch many small local implement/trailer makers. It's keyword-based,
# not exhaustive -- check the "Matched Vahan entities" column if a
# maker's number still looks inflated by non-passenger-vehicle volume.
#
# NOTE: this only fixes the Maker Watchlist. Segment Overview's national/
# state totals have no maker dimension to filter by, so they still
# include all ~620K+ tractors nationally within "Personal" -- narrowing
# that would need a separate Vehicle Class based scrape.
TRACTOR_EXCLUDE_KEYWORDS = [
    "TRACTOR", "SWARAJ", "TAFE", "JOHN DEERE", "CNH INDUSTRIAL",
    "AGRI MACHINERY", "AGRICULTURAL MACHINERY", "FARM MACHINERY",
    "FARM EQUIPMENT", "AGRO", "AGRICULTURE",
]

MONTH_ORDER = [
    "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
]

# Makers to surface on the dashboard, one restricted exact-match list per
# segment (display name -> one exact Vahan maker name each). Matching is
# case-insensitive but NOT a substring match -- e.g. "TATA MOTORS LTD"
# will NOT also match "TATA MOTORS PASSENGER VEHICLES LTD". Edit either
# dict to add/remove makers or entities for that segment's view.
PERSONAL_MAKER_WATCHLIST = {
    "Maruti Suzuki": "MARUTI SUZUKI INDIA LTD",
    "Mahindra & Mahindra": "MAHINDRA & MAHINDRA LIMITED",
    "Tata Motors": "TATA MOTORS PASSENGER VEHICLES LTD",
    "Hyundai": "HYUNDAI MOTOR INDIA LTD",
    "Toyota": "TOYOTA KIRLOSKAR MOTOR PVT LTD",
    "Kia": "KIA INDIA PRIVATE LIMITED",
    "Tata Motors (EV)": "TATA PASSENGER ELECTRIC MOBILITY LTD",
    "Skoda/Volkswagen": "SKODA AUTO VOLKSWAGEN INDIA PVT LTD",
    "MG Motor": "JSW MG MOTOR INDIA PVT LTD",
    "Mahindra Electric": "MAHINDRA ELECTRIC AUTOMOBILE LTD",
    "Honda": "HONDA CARS INDIA LTD",
    "Renault": "RENAULT INDIA PVT LTD",
    "Nissan": "NISSAN MOTOR INDIA PVT LTD",
}

COMMERCIAL_MAKER_WATCHLIST = {
    "Mahindra & Mahindra": "MAHINDRA & MAHINDRA LIMITED",
    "Tata Motors": "TATA MOTORS LTD",
    "Ashok Leyland": "ASHOK LEYLAND LTD",
    "Maruti Suzuki": "MARUTI SUZUKI INDIA LTD",
}

# Fuel groups: display name -> exact list of Vahan's raw "Fuel" values that
# belong in it. Every one of Vahan's ~36 raw fuel values is assigned to
# exactly one group (verified against real data) so volumes/shares don't
# double-count and group shares sum to the true total. Matching is EXACT
# (see growth.exact_set_matcher), not substring, since e.g. a naive
# substring match on "PETROL" would also catch "PETROL/CNG" -- which
# belongs in CNG, not Petrol, since it's a dual-fuel vehicle.
FUEL_GROUPS = {
    "Petrol": ["PETROL", "PETROL(E20)"],
    "Diesel": ["DIESEL"],
    "CNG": [
        "CNG ONLY", "PETROL/CNG", "PETROL(E20)/CNG", "BIO-CNG/BIO-GAS",
        "HCNG", "DUAL DIESEL/CNG", "DUAL DIESEL/BIO CNG",
    ],
    "Electric": ["PURE EV", "ELECTRIC(BOV)"],
    "Hybrid": [
        "STRONG HYBRID EV", "PLUG-IN HYBRID EV", "PETROL/HYBRID",
        "PETROL(E20)/HYBRID", "DIESEL/HYBRID", "PETROL(E20)/HYBRID/CNG",
        "PETROL/HYBRID/CNG",
    ],
    "LPG": ["LPG ONLY", "PETROL/LPG", "PETROL(E20)/LPG"],
    "Other": [
        "BIO-DIESEL(B100)", "BIO-METHANE", "DI-METHYL ETHER",
        "DUAL DIESEL/LNG", "ETHANOL(E100)", "FLEX-FUEL(BIO-DIESEL)",
        "FLEX-FUEL(ETHANOL)", "FUEL CELL HYDROGEN", "HYDROGEN(ICE)", "LNG",
        "METHANOL", "NOT APPLICABLE", "PETROL/METHANOL", "SOLAR",
    ],
}
