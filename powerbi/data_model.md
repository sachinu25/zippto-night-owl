# Power BI data model: star schema

Source: `powerbi/data/*.parquet`, written by `python -m powerbi.export_data` (a step of `run_all.py`). These files have order rows, so they are not in the public repository.
The files are exported from the same validated tables (`data/processed/*`, `reports/tables/*`) that
the Streamlit dashboard and the SQL answers use. Nothing is recalculated during export except the
key columns.

```
                     DimDate ──┐        ┌── DimHour
                               │        │
 DimCustomer ──► FactOrders ◄──┼────────┤◄── DimCity ──► FactStoreCosts ◄── DimStore
       │            ▲          │        │      │               ▲
       │            │          ▼        ▼      ▼               │
       │      DimExperimentGroup ──► FactRefunds         DimDate (date_key)
       │            │
       └──► FactExperiment ◄── DimCity        FactExperimentWeekly ◄── DimExperimentGroup
                                               FactForecast / FactHourlyForecast ◄── DimDate
   Disconnected lookups: CityRecommendations (1:1 DimCity), StoreBreakEven (1:1 DimStore),
                         ExperimentResults, ScenarioResults
```

## Tables

| Table | Grain | Rows | Key columns | Notes |
|---|---|---:|---|---|
| FactOrders | order (delivered and cancelled) | 325,642 | order_id | Cancelled rows have zero economics. Their basket is kept in `basket_value`. `store_cost_alloc` is the order's share of its store-night's ₹2,300. |
| FactRefunds | refund | 10,005 | refund_id | Keys are the **parent order's** date, hour, city, store and arm, so refunds land where the sale was made. `refund_date` is the actual refund date, kept as an attribute. |
| FactStoreCosts | store × night since launch | 896 | (store_id, date_key) | 16 night-enabled stores × 56 nights, **including zero-order nights** (none in this data). `store_cost = allocated_cost + unabsorbed_cost`. |
| FactExperiment | assigned user | 42,000 | customer_id | Every assigned user, including those with zero orders (the ITT denominator). Outcomes cover nights since launch. |
| FactExperimentWeekly | week × arm | 16 | (week_num, group_key) | Night orders and assigned users. Lift and CIs come from the Python readout. |
| FactForecast | date × series | 420 | (date_key, series) | `kind` = Actual / Forecast. Forecast rows carry 80% and 95% intervals and the model name. |
| FactHourlyForecast | date × hour | 112 | (date_key, hour) | Night hours 00–03, top-down from the daily forecast, `label = FORECAST`. |
| DimDate | day | 140 | date_key (yyyymmdd) | 2026-08-03 to 2026-12-20. `is_post_launch`, `week_num`, `period_flag` (Pre-launch / Since launch / Forecast window). Mark it as the date table. |
| DimHour | IST hour | 24 | hour | `period` (Night = 00:00–03:59 IST), `hour_band`, `rider_cost_per_order`. |
| DimCity | city | 4 | city_key | Bengaluru=1, Mumbai=2, Gurugram=3, Hyderabad=4 (palette slot order). |
| DimStore | store | 28 | store_id | `city` is an attribute only (see filter paths). `night_enabled`. |
| DimCustomer | customer | 42,000 | customer_id | Home city (attribute), signup month and cohort, validated `segment`. |
| DimExperimentGroup | arm | 2 | group_key | control (pays ₹25 at night), free_delivery (₹0). |
| CityRecommendations | city | 4 | city_key | Expand / Optimize / Maintain / Restrict, with evidence, assumptions and confidence. |
| StoreBreakEven | store | 16 | store_id | Break-even orders per store-night, status. |
| ExperimentResults | metric | 14 | metric | Means, CIs, p-values, Holm p-values from the Python readout. |
| ScenarioResults | scenario | 11 | scenario | `kind` = OBSERVED / HYPOTHETICAL. |

## Relationships

Every relationship is **many-to-one, single direction (dimension filters fact)**. None is
bidirectional.

| From (many) | To (one) | Active |
|---|---|---|
| FactOrders[date_key] | DimDate[date_key] | yes |
| FactOrders[hour] | DimHour[hour] | yes |
| FactOrders[city_key] | DimCity[city_key] | yes |
| FactOrders[store_id] | DimStore[store_id] | yes |
| FactOrders[customer_id] | DimCustomer[customer_id] | yes |
| FactOrders[group_key] | DimExperimentGroup[group_key] | yes |
| FactRefunds[date_key / hour / city_key / store_id / customer_id / group_key] | same dimensions | yes |
| FactStoreCosts[date_key] | DimDate[date_key] | yes |
| FactStoreCosts[city_key] | DimCity[city_key] | yes |
| FactStoreCosts[store_id] | DimStore[store_id] | yes |
| FactExperiment[customer_id] | DimCustomer[customer_id] | yes (1:1 in practice, set as many-to-one) |
| FactExperiment[city_key] | DimCity[city_key] | yes |
| FactExperiment[group_key] | DimExperimentGroup[group_key] | yes |
| FactExperimentWeekly[group_key] | DimExperimentGroup[group_key] | yes |
| FactForecast[date_key], FactHourlyForecast[date_key] | DimDate[date_key] | yes |
| CityRecommendations[city_key] | DimCity[city_key] | yes |
| StoreBreakEven[store_id] | DimStore[store_id] | yes |

### Why the facts carry `city_key` and `group_key` directly

A customer's home city, a store's city and an order's city are the same in this data, but routing a
city filter through DimStore or DimCustomer would create **two paths** from DimCity to FactOrders,
which Power BI either rejects or resolves ambiguously. Every fact therefore has its own `city_key`, and
`DimStore[city]` and `DimCustomer[city]` are plain attributes with no relationship to DimCity.

### Filters that deliberately do not reach a table

| Slicer on | Reaches FactStoreCosts? | Why |
|---|---|---|
| DimHour | no | A store-night spans all four night hours. Its cost reaches an hour view only through the orders it was allocated to. |
| DimExperimentGroup | no | Store cost is shared by both arms' orders. |
| DimCustomer | no | Same reason. |
| DimDate, DimCity, DimStore | yes | A store-night belongs to one date, city and store. |

| Slicer on | Reaches FactExperiment? | Why |
|---|---|---|
| DimDate, DimHour | no | Experiment outcomes are already "nights since launch" at user grain. Turn off date and hour slicer interactions with experiment visuals (Format → Edit interactions) so the visuals do not appear to respond. |

## The store-night cost rule (no double counting)

1. A store-night **with orders** has its ₹2,300 spread equally over those orders
   (`FactOrders[store_cost_alloc]`). Summing over any slice of orders gives that slice's fair share,
   and the slices add up to the total.
2. A store-night **with zero orders** has no order to carry its cost. The cost stays in
   `FactStoreCosts[unabsorbed_cost]`.
3. `[Night Store Cost] = [Allocated Store Cost] + [Unabsorbed Store Cost]`. The second term is
   added only while the filter context still contains whole store-nights: all four night hours are
   visible and there is no customer, arm or promo filter.
4. Result: date, city and store views include the full cost-sheet amount (₹20,60,800 since launch).
   Hour, arm and customer views include only the allocated cost. No view counts a rupee twice.
   `validate_measures.py` tests this on a synthetic zero-order store-night. The real data has none.

## Timezone

All time keys are **IST**. `legacy_pos` rows had UTC timestamps (ending in `Z`) and were converted
(+5:30) during cleaning, so `FactOrders[hour]` and `DimHour[period]` are already correct. Do not
convert again in Power Query.

## Import settings

* Get data → Parquet (folder `powerbi/data`), or the CSVs from `python -m powerbi.export_data --csv`.
* Data types: `date_key` and `hour` whole number; INR columns fixed decimal; `DimDate[date]` date.
* Hide all key columns and the raw numeric fact columns. Expose measures only.
* Sort `DimHour[hour_label]` by `hour`, `DimDate[weekday]` by `weekday_num`, and
  `DimCity[city]` by `city_key`.
* Size: about 13 MB of parquet. Import mode takes a few seconds. No DirectQuery is needed.
