# Vahan Registration Dashboard

Fetches vehicle registration statistics from the public
[Vahan Dashboard](https://vahan.parivahan.gov.in/vahan4dashboard/vahan/view/reportview.xhtml)
(state/RTO-wise registration counts, publicly published by the Ministry of
Road Transport & Highways) and presents them in a local Streamlit
dashboard: a Personal-vs-Commercial segment view and a Fuel Overview
(Petrol/Diesel/CNG/Electric/Hybrid/LPG/Other), both with
month-over-month / year-over-year growth, plus curated maker watchlists
with market share within each segment and within each fuel group, for a
pinned set of scopes (currently All India and Uttar Pradesh).

## How it works

The Vahan dashboard is a JSF/PrimeFaces app with no public API — filters
are `<select>` dropdowns and the report table is redrawn via AJAX after
clicking Refresh. `vahan_dashboard/scraper.py` drives a real (headless)
Chromium browser via [Playwright](https://playwright.dev/python/) to set
the same filters a human would and parses the resulting HTML table.

The site only shows one 2-D pivot (one Y-axis, one X-axis) at a time, so
the dashboard's data is assembled from several such pivots (see
`vahan_dashboard/jobs.py`):

- **National**: Y=State, X={Fuel, Vehicle Category, Month Wise}; plus
  Y=Vehicle Category and Y=Maker, both x Month Wise (segment/maker
  monthly trend), Y=Maker x {Vehicle Category, Fuel} (maker x
  segment/fuel, annual), Y=Vehicle Category x Fuel (segment x fuel,
  annual), and Y=Maker x Fuel filtered to just LMV or LGV (segment-scoped
  maker x fuel, annual -- see below)
- **Per state**: Y=Rto, X={Vehicle Category, Month Wise}; Y=Maker,
  X={Fuel, Vehicle Category, Month Wise}; Y=Vehicle Category x
  {Month Wise, Fuel}; Y=Maker x Fuel filtered to LMV/LGV (selecting a
  specific state is what makes "Rto" available as a Y-axis option in the
  first place, so this doubles as the RTO-wise breakdown)

Any job with X=Month Wise is fetched for **both the requested year and the
year before it**, so growth can be computed (see below). Other jobs
(annual Fuel/Vehicle Category breakdowns) are fetched for the requested
year only.

Beyond the Y-Axis/X-Axis dropdowns, the page also has a collapsible
**filter sidebar** (toggled via `.ui-layout-toggler-west`, hidden by
default -- `scraper._select`'s raw JS `evaluate`/`querySelector().click()`
approach works on it regardless of that CSS visibility state) holding FOUR
checkbox groups stacked top to bottom, each narrowing whatever 2-D pivot
is currently shown to just the checked values: **Vehicle Category**
(`VhCatg`) and **Norms** share one Refresh button
(`config.SELECTORS["vehicle_category_refresh_button"]`); **Fuel** (`fuel`)
and **Vehicle Class** share a second
(`config.SELECTORS["fuel_refresh_button"]`) -- confirmed by each group's
on-screen vertical position relative to the two buttons, not by name or
id order; re-verify by position if this ever needs re-capturing.
Confirmed live: checking "LIGHT MOTOR VEHICLE" while viewing Maker x Fuel
drops every maker with zero LMV volume from the result, and the two
filters compose (LMV + Petrol together return fewer registrations than
either alone, with no leakage into later unrelated fetches).
`jobs.SEGMENT_MAKER_FUEL_JOBS` uses the Vehicle Category checkbox
(`scraper.set_vehicle_category_filter`) to fetch a genuinely segment-scoped
Maker x Fuel breakdown (LMV only / LGV only); `jobs.fetch_fuel_scoped_month_data`
uses the Fuel checkbox (`scraper.set_fuel_filter`, `config.FUEL_GROUPS`'
raw label lists resolved to the Fuel panel's opaque numeric checkbox
values at runtime) to fetch a Fuel-and-Segment-scoped Maker x Month Wise
breakdown for the redesigned monthly table's Fuel selector.

Each pivot's rows are stored in SQLite (`data/vahan.db`) tagged with scope,
state, axes, year, vehicle_category, month, rto, and fuel_filter, so the
dashboard can look up/re-pivot any combination that's been fetched without
colliding with any other tagged variant.

## Dashboard layout

The dashboard was redesigned (from an earlier version that stacked every
scope and a dozen sections on one long page) around two comprehensive
tables plus the district map, one Segment/Scope/Fuel choice at a time
instead of showing every combination simultaneously:

- **Segment** (Personal or Commercial, `config.SEGMENTS` -- no "All"
  option anymore, since the redesigned tables show one TIV/M&M/Market
  Share series, not several side by side), **Scope** (All India, or
  State -- a dropdown built from `config.PINNED_SCOPES`, currently just
  Uttar Pradesh, the only state with RTO/dealership data), and **Fuel**
  (All, or one `config.FUEL_GROUPS` key) sit at the top and drive
  everything below.
- **Monthly table**: one row per calendar month (Jan-Dec) plus a Total
  (year-to-date) row, with the two most recent years' TIV (every maker's
  registrations within the selected Segment/Fuel), M&M (Mahindra & Mahindra
  Limited's registrations, tractor-division entities excluded), and Market
  Share side by side, plus MoM and YoY growth for both volume and share
  (`growth.segment_month_table`). This replaced the old Segment Overview
  metric cards, the separate Personal/Commercial trend line charts, the
  Maker Watchlist tables, the Fuel Overview table, and the Fuel-wise Maker
  Watchlist heatmap -- all of that is now one table. Fuel = "All" comes
  from the regular fetch (`jobs.SEGMENT_MAKER_MONTH_JOBS`); any other Fuel
  choice needs the separate, opt-in `jobs.fetch_fuel_scoped_month_data`
  fetch first (fetching every fuel group up front would add ~28 fetches
  per scope to every regular refresh) -- the dashboard shows a plain "not
  fetched yet" message otherwise.
- **RTO & Dealership View** (Uttar Pradesh only): a **Sub-state** filter, a
  **Report by** toggle (RTO or Dealership row granularity --
  `dealer_mapping.rto_level_rollup` / `dealer_mapping.dealership_maker_rollup`),
  and an entity picker narrow one comprehensive TIV/M&M/Market Share table
  (current month + MoM + YoY, not a full 12 months -- the per-RTO fetch
  only ever pulls three month snapshots, see below) to whatever's selected.
  This replaced the old dealership rollup table, its RTO-level-detail
  expander, and the separate RTO/Dealership drill-down selectors.
- **District Growth Map**: unchanged in spirit (YoY choropleth, segment-aware,
  grey-out for the Sub-state filter), just re-wired to the new layout.

The RTO/Dealership table and district map derive their own "latest
reported month" from whatever's actually tagged in the per-RTO data
(`app._periods_from_tagged_months`) rather than reusing the monthly
table's, because the per-RTO fetch (`jobs.fetch_up_rto_maker_data`, ~230
fetches) is expensive and only refreshed on demand -- it routinely lags
the regular monthly data by a month or more, and assuming they're in sync
caused a real bug (an empty snapshot crashing pandas' groupby) during
this redesign.

## Segments, makers, and growth

Data concepts referenced below (segments, fuel groups, market share
definitions, tractor exclusion) are still exactly as documented -- only
the *tables that display them* changed shape (see "Dashboard layout"
above). Treat mentions of "Maker Watchlist", "Fuel Overview", "Fuel-wise
Maker Watchlist", or per-segment trend charts as historical/mechanism
notes, not current UI elements.

- **Segments**: "Personal" = Light Motor Vehicle (LMV), "Commercial" =
  Light Goods Vehicle (LGV), per `config.SEGMENTS`. Vahan represents this
  category two ways depending on which axis it's on (full name as a row
  label, abbreviated code as a column), both are recorded there.
- **Segment selector**: the "Segment" control near the top (All /
  Personal / Commercial) is global and every section respects it -- "All"
  shows both segments side by side everywhere (Segment Overview, Maker
  Watchlist, Fuel Overview, Fuel-wise Maker Watchlist, the RTO/Dealership
  table, and the district growth map all narrow to just that segment when
  one is picked, instead of only some sections responding).
- **Growth coloring**: every MoM/YoY figure is green for growth, red for
  degrowth. `st.metric` deltas get this for free from Streamlit; table
  columns (MoM/YoY % and pts, across the Maker Watchlist, Fuel Overview,
  Fuel-wise Maker Watchlist, and Dealership tables) use `app.style_growth`,
  a small pandas Styler helper, since `column_config` alone doesn't do
  conditional cell coloring.
- **Segment Overview trend chart**: one line chart **per segment**, shown
  side by side (not one combined chart with all segments' lines mixed
  together) -- each has just that segment's current + prior year lines.
- **Segment Overview growth**: MoM = latest available month vs. the month
  before it (across the year boundary into December if the latest month
  is January). YoY = latest available month vs. the same month the year
  before. "Latest available month" is just the last month column Vahan
  renders for the current year — it doesn't render columns for months
  that haven't happened yet. See `vahan_dashboard/growth.py`.
- **Segment Overview also shows Mahindra & Mahindra's market share**
  (same tractor-excluded Maker x Vehicle Category data as the Maker
  Watchlist below it), as its own prominent metric right next to the
  segment's volume metrics: current-year share next to the MoM volume
  metric (now with its own MoM point-change delta too — see below),
  prior-year share + YoY point change next to the YoY volume metric.
- **Maker Watchlist**: always scoped to the selected segment(s) — never a
  mixed total across all vehicle categories. For each segment it shows,
  per maker: registrations, **market share** (that maker's registrations
  in the segment / *all* makers' registrations in that segment, for the
  current year), and **MoM (pts)**. This comes from the annual Maker x
  Vehicle Category breakdown, since the site has no single pivot
  combining maker, segment, *and* month together.
  Each segment has its own fixed, *exact*-match list of makers: display
  name -> one exact Vahan maker name each (`config.PERSONAL_MAKER_WATCHLIST`
  and `config.COMMERCIAL_MAKER_WATCHLIST`) — e.g. `"TATA MOTORS LTD"`
  (Commercial) will not also match `"TATA MOTORS PASSENGER VEHICLES LTD"`
  (Personal); they're deliberately two different entities. Edit either
  dict to add/remove makers; the table's "Matched Vahan entities" column
  shows exactly which raw Vahan maker row matched each entry so you can
  verify or fix a name.
- **Month-over-month market share, everywhere.** Maker x Vehicle Category,
  Maker x Fuel, and Vehicle Category x Fuel all lack a Month-Wise axis of
  their own (X-axis is already taken), so MoM market share used to be
  impossible for M&M's share, the Maker Watchlist, Fuel Overview, and the
  Fuel-wise Maker Watchlist alike. It turns out the Vahan page has a
  **third, independent control** beyond the Y-Axis/X-Axis dropdowns: a
  month drill-down select next to the report title (only present on
  Calendar Year reports) offering the bare year (full-year/YTD) plus one
  option per month with data so far. Selecting a month narrows whatever
  2-D pivot is currently shown down to just that month — confirmed live
  for all three axis combos above, and it composes with the Vehicle
  Category checkbox filter too. `jobs.fetch_mom_data` /
  `jobs._fetch_mom_pair` discover the latest available month this way and
  fetch it plus the month before (wrapping to December of the prior year
  for January), tagging rows with a `month` column; `growth.mom_segment_share`
  / `growth.mom_group_share` / `growth.mom_maker_group_share` compare the
  two snapshots directly (both are true single-month totals, so no
  YTD-vs-full-year distortion the way the annual comparisons have). See
  `scraper.set_month_drilldown` / `scraper.list_available_months`.
- **Tractors are excluded from the Maker Watchlist.** Vahan's Vehicle
  Category scheme (LMV/LGV/etc) has no separate tractor bucket — they're
  folded into LMV (confirmed directly: Y=Vehicle Class shows a distinct
  "AGRICULTURAL TRACTOR" row, ~620K nationally, about 17% of the national
  LMV total). Since maker-level data lets us identify *which* entities are
  tractor/farm-equipment businesses (e.g. Mahindra's Tractor and Swaraj
  divisions, Sonalika, TAFE, Escorts Kubota, John Deere, Eicher Tractors,
  CNH Industrial), `config.TRACTOR_EXCLUDE_KEYWORDS` filters them out of
  *both* the numerator (a watchlist maker's count) and the denominator
  (total market) for every segment, before computing market share. The
  Maker Watchlist shows how many entities were excluded in an expander.
  This is keyword-based, not exhaustive — check that expander if a
  maker's share still looks inflated.
  **Segment Overview is not corrected** by this: its national/state
  totals have no maker dimension to filter by, so "Personal" there still
  includes all tractors. Narrowing that would need a separate scrape
  (Y=Vehicle Class, which does have the distinct rows) subtracted from
  the Vehicle Category total, monthly, for every pinned scope+year — not
  currently implemented.
- **Pinned scopes**: `config.PINNED_SCOPES` is the list of (label, scope,
  state_code) shown together on the dashboard — currently All India and
  Uttar Pradesh. Add more states there once you've fetched their
  per-state data (see below).

## Fuel

- **Fuel Overview**: always scoped to the selected segment(s), same as
  Maker Watchlist and for the same reason -- a fuel breakdown that
  ignored the Personal/Commercial selector wouldn't actually respond to
  it. One table per segment per pinned scope, a row per fuel group with
  volume, market share %, **Share MoM (pts)**, and Share YoY (pts). Volume/
  market share/YoY come from the annual Vehicle Category x Fuel breakdown
  (see `growth.annual_group_share`); Share MoM comes from the month
  drill-down snapshot pair instead (see `growth.mom_group_share` and the
  "Month-over-month market share, everywhere" note above) — blank if
  that drill-down wasn't fetched for this scope.
- **Fuel groups** (`config.FUEL_GROUPS`): Petrol, Diesel, CNG, Electric,
  Hybrid, LPG, Other — each an exact, non-overlapping list of Vahan's ~36
  raw fuel values (e.g. `"PETROL/CNG"` goes in CNG, not Petrol, since it's
  a dual-fuel vehicle; `"STRONG HYBRID EV"` goes in Hybrid, not Electric,
  since it still has a combustion engine). Matching is exact
  (`growth.exact_set_matcher`), not substring — a naive substring match
  on `"PETROL"` would wrongly also catch `"PETROL/CNG"`. Verified against
  real fetched data that every raw value is covered with no overlaps.
- **Fuel-wise Maker Watchlist**: one **heatmap** per segment (maker x fuel
  group, color = market share %, one sequential blue hue, makers sorted by
  their combined share so the darkest cells cluster near the top); the
  full table (registrations + share + **MoM (pts)** per fuel group) for
  that segment's watchlist is available in an expander below each heatmap.
  The heatmap itself is the annual figure (`Maker x Fuel` has no month
  dimension of its own); MoM (pts) in the expander table comes from the
  month drill-down snapshot pair instead (see `growth.mom_maker_group_share`
  — not `mom_group_share`, which would share against the maker's own
  fuel-mix total rather than the fuel group's whole market). Tractor
  entities excluded from both numerator and denominator throughout, same
  as the segment Maker Watchlist.
  **Truly segment-scoped**: this uses `Maker x Fuel` pre-filtered to just
  that segment's vehicle category (LMV for Personal, LGV for Commercial)
  via a checkbox filter panel on the Vahan page (`VhCatg`, separate from
  the Y-Axis/X-Axis dropdowns -- see `scraper.set_vehicle_category_filter`
  and `jobs.SEGMENT_MAKER_FUEL_JOBS`). So "market share" here is a maker's
  registrations in a fuel *within that segment* / all makers' registrations
  in that fuel *within that segment* -- it sums close to 100% across a
  segment's own watchlist makers, not diluted by two-wheelers or other
  vehicle types the way an all-vehicle-types total would be. The remaining
  gap from 100% is other (non-tractor) makers in that segment who aren't on
  either watchlist.

## RTO & Dealership View, and the district growth map (Uttar Pradesh only)

- **RTO -> Sub-State / District / Dealership mapping**
  (`data/up_rto_dealer_mapping.csv`, loaded by `vahan_dashboard/dealer_mapping.py`):
  the organization's own territory sheet for all 76 UP RTOs, joined onto
  Vahan's `Rto` row labels by exact match (verified against every RTO Vahan
  currently reports for UP -- no fuzzy matching needed). Columns:
  `rto_name, sub_state, district, dealership`. `sub_state` is one of
  `"Western UP"` / `"Central & Eastern UP"`. `district`/`dealership` are
  kept exactly as the organization's sheet has them (often a town name
  rather than the technical revenue-district name, e.g. `"NOIDA"` rather
  than "Gautam Buddha Nagar", `"ORAI"` rather than "Jalaun") -- this file is
  the source of truth for what's displayed and is never auto-corrected.
  Most Western UP RTOs have no dealership on file (blank in the sheet),
  shown as `"(no dealership assigned)"`.
- **RTO & Dealership View**: Uttar Pradesh only (the mapping only covers UP
  so far -- gated on `state_code == "UP"`). A **Sub-state** radio (All /
  Western UP / Central & Eastern UP) filters the table. Per active segment,
  the **dealership rollup** table shows, for the latest reported month:
  **Total Volume** (all makers, that dealership's RTOs combined),
  **M&M Volume**, **M&M MoM %** / **M&M YoY %** (volume growth),
  **M&M Market share %** (M&M Volume / Total Volume), and
  **M&M Share MoM/YoY (pts)**. An **RTO-level detail (annual)** expander
  below it still shows the plain annual `Rto x Vehicle Category` total per
  RTO, for reference (unaffected by the maker-level rework).
  This needed a THIRD Vahan control beyond the Y/X axis dropdowns, the
  Vehicle Category checkbox, and the month drill-down: the **RTO filter
  dropdown** (`#selectedRto_input`) scopes whatever report is showing down
  to just one RTO -- same mechanism as the State filter, confirmed live and
  cross-checked against `Rto x Month Wise`'s own total for the same
  RTO/month (`scraper.set_rto_filter` / `scraper.list_rto_filter_options`).
  `jobs.fetch_up_rto_maker_data` loops all 76 RTOs, fetching `Maker x
  Vehicle Category` scoped to each one at three month drill-down snapshots
  (latest month, the month before, and the same month last year -- the
  minimum for both MoM and YoY without the YTD-vs-full-year distortion
  documented in `growth.py`). That's ~228 fetches, roughly 15-30 minutes;
  not part of the regular `fetch_data.py` run since it's UP-specific and
  substantially slower than everything else combined -- run it directly:
  `python -c "from vahan_dashboard.jobs import fetch_up_rto_maker_data; ..."`
  (see the function's docstring for the year/month arguments) whenever the
  dealership table needs refreshing.
  `dealer_mapping.dealership_maker_rollup` does the actual rollup (RTO -> 
  dealership, three snapshots -> MoM/YoY) -- No tractor exclusion here
  (unlike the Maker Watchlist), since Total Volume is meant to represent
  the whole territory, tractors included.
- **Dealership / RTO drill-down selectors**: two selectboxes above the
  dealership rollup table let a user narrow every table in this section to
  one dealership and/or one specific RTO, instead of always seeing every
  dealership/RTO in the selected sub-state. The RTO selectbox cascades from
  the dealership choice (options = just that dealership's RTOs) but either
  can be left on "All" independently. Picking a specific RTO also adds a
  **maker-by-maker breakdown for just that RTO** (`dealer_mapping.rto_maker_detail`
  -- Volume, Market share %, MoM %, YoY %, Share MoM/YoY (pts), one row per
  maker with nonzero volume that month; Vahan's raw grid lists every
  manufacturer it knows about including ones with zero sales at that RTO,
  so zero-volume rows are dropped rather than burying real data under ~60
  rows of zeros).
- **District Growth Map**: a real Uttar Pradesh district-boundary
  choropleth (green = growth, red = degrowth, diverging around 0% YoY).
  District boundaries come from a third-party public dataset --
  [udit-001/india-maps-data](https://github.com/udit-001/india-maps-data)
  on GitHub, saved locally at `data/up_districts.geojson` (75 features,
  current official district names, e.g. "Prayagraj" not "Allahabad") --
  Vahan itself has no geographic boundary data. `vahan_dashboard/up_map.py`
  aggregates the same per-RTO `Maker x Vehicle Category` month drill-down
  data as the Dealership table (see above) up from RTO to district,
  summed across all makers for the active segment(s)' LMV/LGV code --
  **respects the Segment selector**: Personal-only, Commercial-only, or
  both combined for "All" (matching what "All" means everywhere else in
  this dashboard, not literally every Vahan vehicle category). Computes
  YoY growth for the latest reported month and joins onto the GeoJSON's
  `district` property. Since our mapping's `district` labels are often
  town names (see above), `up_map.DISTRICT_ALIASES` is a **separate**
  translation layer used only for this geographic join (e.g. `"NOIDA"` ->
  `"Gautam Buddha Nagar"`, `"ORAI"` -> `"Jalaun"`, `"PADRAUNA"` ->
  `"Kushinagar"`, plus spelling variants like `"FEROZABAD"` ->
  `"Firozabad"`) -- it does not change what the RTO/Dealership tables
  display, only which map polygon a district's growth figure paints. All
  75 of UP's districts currently resolve cleanly; a district that didn't
  would show up in an expander below the map rather than being silently
  dropped.
  Districts outside the currently-selected sub-state stay visible (full
  state outline, so the shape never looks broken) but shaded flat grey
  with a "outside selected sub-state" hover note, rather than disappearing
  -- see `up_map.build_growth_choropleth`'s `active_districts` param.

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

## Fetching data

Data is only fetched when you ask for it (no background schedule).

```bash
# National pivots only (~14 fetches plus MoM snapshots -- most of it is the
# ~1,900-row national maker list, paginated, fetched twice each for
# Vehicle Category and Fuel breakdowns to support YoY market share, plus
# jobs.fetch_mom_data's current+prior-month drill-down pairs for MoM)
python fetch_data.py --all-states-only

# Add per-state drill-down (RTO, Maker, segment, fuel) for specific states
# (annual/monthly jobs plus MoM drill-down pairs -- roughly 3-6 min per
# state depending on how many makers/RTOs it has)
python fetch_data.py --states UP KA DL

# All 36 states (likely 30-60+ minutes - be considerate, see note below)
python fetch_data.py

# Watch the browser while it works (debugging)
python fetch_data.py --states UP --no-headless --verbose
```

If you add a state to `config.PINNED_SCOPES`, fetch its per-state data
with `--states <CODE>` first or its section will just show "No data yet".

## Running the dashboard

```bash
streamlit run app.py
```

Opens at http://localhost:8501. It reads whatever is currently in
`data/vahan.db`, and has a **Fetch now** button in the sidebar to trigger
scraping without leaving the browser.

## Deployment (Streamlit Community Cloud)

This repo is set up for a **view-only** deployment -- scraping doesn't run
on the deployed instance, only local:

- `data/vahan.db` (scraped data, grows unbounded) and
  `data/up_rto_dealer_mapping.csv` (the organization's own dealer/territory
  data) are in `.gitignore` and never pushed. `data/up_districts.geojson`
  (public map boundaries) is small and not sensitive, so it stays in the
  repo.
- Playwright + headless Chromium are unreliable on Streamlit Community
  Cloud's resource-constrained, ephemeral containers, so rather than
  fight that, the deployed app just doesn't scrape.

**To deploy:**
1. Push this repo to GitHub (a public repo is fine -- no sensitive data
   is tracked, see above).
2. On [share.streamlit.io](https://share.streamlit.io), create a new app
   pointing at this repo, branch `main`, main file `app.py`.
3. In that app's **Settings -> Secrets**, add:
   ```toml
   DEPLOYED = true
   ```
   This hides the "Fetch now" scraping UI and switches the sidebar to a
   "Load data snapshot" uploader instead.
4. To populate/refresh the deployed app's data: run `python fetch_data.py`
   (or use **Fetch now**) locally as usual, then open the deployed app and
   upload the resulting `data/vahan.db` through the sidebar's **Load data
   snapshot** uploader. Optionally also upload
   `data/up_rto_dealer_mapping.csv` there (separate, clearly-labeled
   uploader) to enable the RTO & Dealership View / District Growth Map on
   that instance -- skip it if that data shouldn't leave your machine at
   all.
5. Uploaded files live only in that container's ephemeral storage and are
   **lost whenever Streamlit Cloud restarts the app** (e.g. after a period
   of inactivity) -- re-upload if the dashboard comes back empty.

Running locally (`DEPLOYED` secret absent/false) is unaffected -- **Fetch
now** keeps working exactly as before.

## Notes / limitations

- Only the current year (+ prior year for growth) is fetched by default
  (`--year` to change the base year).
- If the government site changes its page layout, the element ids in
  `vahan_dashboard/config.py` (`SELECTORS`) may need re-capturing: open
  the reportview page, open devtools, and inspect the relevant `<select>`
  elements' `id` attributes.
- "Vehicle Category Group" is intentionally not used as an X-axis choice
  in the default jobs — it renders a nested two-row header the table
  parser doesn't handle; everything else here uses single-row headers.
- Be a considerate scraper: fetching all 36 states' per-state jobs means
  ~200+ report fetches (RTO/Maker/segment, several paginated, monthly
  ones doubled for growth) in one run; avoid parallelizing multiple
  scraper instances against the government site at once, and avoid
  re-running full national fetches more than once a day or so.
- `vahan_dashboard/mapping.py` and `build_rto_mapping_template.py` (an
  RTO -> your-organization's-zone mapping) are still in the codebase but
  not currently wired into the dashboard UI — removed for now, may come
  back.
