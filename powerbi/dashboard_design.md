# Power BI report design: six pages

This is a build specification. Each page lists its visuals, the measures they use, and its
interactions. The layout is a 16:9 canvas (1280 × 720) with the same grid on every page:
- a 48 px header (title, data-freshness card, page navigator);
- a slicer row;
- a KPI band;
- two content rows.

Themes: `theme.json` (light) and `theme_dark.json` (dark), both from the validated dataviz palette.
Cities always use the same colours: Bengaluru blue, Mumbai orange, Gurugram aqua, Hyderabad yellow.
Colour follows the entity, never its rank.

## Global elements (on every page)

| Element | Build |
|---|---|
| Page navigator | Insert → Buttons → Navigator → Page navigator, top right |
| Slicers | DimCity[city] (tile), DimDate[period_flag], DimHour[period], DimExperimentGroup[group_label]. Sync them across pages (View → Sync slicers) except on the Experiment and Forecast pages. |
| Data freshness | Card: `"Data through " & FORMAT(MAX(FactOrders date), "d mmm yyyy")`, or a text box with the date from `dashboard/data/build_info.json` |
| Theme toggle | Two bookmarks, *Light* and *Dark*, each capturing a page background and visual container colours, behind a two-state button. Power BI cannot switch themes at run time, so the dark bookmark only re-colours backgrounds. Publish the dark variant by importing `theme_dark.json`. |
| Reset filters | Bookmark *Reset* (data only, all slicers cleared) behind a button |
| Metric info | ⓘ button → bookmark showing a text box with the definition from `dax_measures.md` |
| Labels | HYPOTHETICAL and FORECAST visuals carry those words in their title, as the Streamlit app does |

## 1. Executive Overview

**Question:** are night orders making or losing money?

| Visual | Fields / measures | Notes |
|---|---|---|
| 6 KPI cards | Delivered Orders, Net Revenue, Contribution Margin, CM per Order, Night Order Share, Experiment Lift % | Card title from `[Dynamic Title CM]`. Conditional colour on CM: status "bad" below 0. |
| Night vs day CM per order | Clustered bar: DimHour[period] × CM per Order | Data labels on; this is the headline −21.52 vs +97.17 |
| CM waterfall (night) | Waterfall: categories Net Revenue, −Rider, −Packaging, −Store; value = matching measure | Uses a disconnected table `WaterfallSteps` (Step, Order) with a SWITCH measure |
| City recommendation table | CityRecommendations: city, category, confidence, action | Conditional icon on category (Expand ▲, Maintain ●, Optimize ◆, Restrict ▼) |
| Narrative | Smart narrative visual, or a card with `[Headline Narrative]` | |
| Weekly night CM trend | Line: DimDate[week_num] × Contribution Margin, filtered to Night | Constant line at 0 |

## 2. Night vs Day

| Visual | Fields / measures | Notes |
|---|---|---|
| Matrix: City × Hour | Rows DimCity[city], columns DimHour[hour_label], values CM per Order | Diverging background (red → grey → blue, centre 0) plus data labels, so the value never relies on colour alone |
| AOV, on-time %, refund rate by period | 3 small clustered bars | |
| Hourly orders and CM | Column: DimHour[hour_label] × Delivered Orders, with a separate line chart for CM per Order below it (no dual axis) | |
| Decomposition tree | Analyze: Contribution Margin; explain by City → Store → Hour → Arm | Hour and arm splits show allocated store cost only (see `data_model.md`) |
| Tooltip page | 320 × 240: Delivered Orders, CM per Order, On-Time % for the hovered city and hour | Page information → Allow use as tooltip |

## 3. Unit Economics

| Visual | Fields / measures | Notes |
|---|---|---|
| Store break-even scatter | X = Orders per Store-Night, Y = CM per Order, details DimStore[store_id], legend city | Constant X line at `[Break-even Orders per Store-Night]` (47.2) |
| Store table | StoreBreakEven: store_id, avg_orders_per_night, break_even_orders, break_even_orders_if_all_paid, status, night_cm | Data bars on night_cm |
| Cost structure | 100% stacked bar per period: Rider, Packaging, Night Store Cost | Shows the fixed share at night (51.9%) |
| Leakage cards | Discounts, Refund GMV, waived night fees (₹3,93,850 from `intel_summary.json`) | |
| **Drill-through** | Target page *Store detail*: drill-through field DimStore[store_id] (and DimCity[city]) | Right-click a city in the matrix or a store in the scatter → Drill through → Store detail: nightly orders vs break-even, hour profile, CM |

## 4. Experiment

Turn off interactions from date and hour slicers on this page. Experiment data is at
assigned-user grain.

| Visual | Fields / measures | Notes |
|---|---|---|
| KPI cards | Assigned Users, Night Orders per Assigned User (by arm), Experiment Lift %, Margin Lift per Assigned User % | |
| Results table | ExperimentResults: metric, treatment_mean, control_mean, rel_lift_pct, rel_lift_ci_low/high, p_value, p_holm | Conditional icon: p_holm < 0.05 |
| Novelty curve | Line: FactExperimentWeekly week_num × rel_lift_pct, with an error band from rel_lift_ci_low/high | The lift falls from about 25% to 3.7% by weeks 15–16 |
| Lift by city | Clustered bar by DimCity of Experiment Lift % | Heterogeneity is not significant (Cochran's Q p = 0.32). Say so in the subtitle. |
| Caveat text | "Free delivery raised night orders per assigned user; it lowered night margin per assigned user. Correlation ≠ causation outside the randomised comparison." | |

## 5. Customer Intelligence

| Visual | Fields / measures | Notes |
|---|---|---|
| Segment table | DimCustomer[segment] × Delivered Orders, CM per Order, Repeat Rate, AOV | Only *validated* segments are labelled as segments (see `docs/` customer section) |
| Repeat rate by cohort | Clustered bar: DimCustomer[signup_cohort] × Repeat Rate, filtered to Night | |
| Top customers | Table, Top N = 20 by Contribution Margin | Customer ids only, no personal data |
| Segment actions | Text or table from `reports/tables/cust_segment_validation.csv` | |

## 6. Forecast & Scenario

| Visual | Fields / measures | Notes |
|---|---|---|
| Forecast line | DimDate[date] × Actual Night Orders and Forecast Night Orders, with a shaded band from Forecast Lower and Upper 95; slicer FactForecast[series] | Title starts with "FORECAST". Model name in the subtitle. |
| Backtest table | `forecast_metrics.csv` imported: model, MAE, RMSE, WAPE, bias | |
| What-if panel | Parameters Night Fee, Share Free, Night Stores, Demand Retention (slicers); cards Scenario Night CM and Scenario vs Observed Night CM | Title: "HYPOTHETICAL - assumptions, not measured". Assumptions listed beside it. |
| Scenario comparison | Clustered bar: ScenarioResults scenario × cm, legend kind (OBSERVED / HYPOTHETICAL) | Conservative / Base / Optimistic presets plus the recommended scenarios A–H |
| Bookmarks | *Conservative*, *Base*, *Optimistic*: each sets the four parameters to the preset values | Base: fee 25, share free 0, stores 2–4 by city, retention 0.90 |

## Accessibility and quality rules

- No dual-axis charts. Two measures on different scales go in two visuals.
- Never use colour alone. Every conditional colour also has an icon or a data label.
- Alt text on every visual (Format → General → Alt text).
- Keep the tab order in reading order (Selection pane → Tab order).
- Text contrast: use the primary and secondary inks from the theme and never put text in a series colour.
- Performance: measures only, no calculated columns on FactOrders. Check the
  Performance Analyzer after building, with a target under 500 ms per visual.
