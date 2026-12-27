# Data dictionary

Source: the official Zippto Night Owl dataset v1.1, copied unchanged into `data/raw/` and never modified. The SHA-256 of every raw file is stored in `reports/data_quality/raw_manifest.json` and checked by `tests/test_cleaning.py::test_raw_files_unchanged`.

## Raw tables

### orders.csv: 340,249 rows, 15 columns, one row per order event

| Column | Type (raw) | Distinct | Missing | Meaning / notes |
|---|---|---|---|---|
| order_id | text | 336,547 | 0 | `O#######` = order. Suffix `-R` = refund row of that order. Prefix `T` = test order. Not unique: 3,702 duplicate rows. |
| customer_id | text | 40,403 | 0 | FK → customers. `C_TEST_QA` = QA account. |
| store_id | text | 28 | 0 | FK → stores. |
| rider_id | text | 240 | 0 | FK → riders. |
| city | text | 13 spellings | 0 | Four real cities spelled 13 ways (`Bombay`, `mumbai`, `BLR`, `Bangalore`, `bengaluru `, `Gurgaon`, `Hyd` …). |
| created_at | text | 333,070 | 0 | **Two formats.** `YYYY-MM-DDTHH:MM:SSZ` = UTC (all and only `legacy_pos`, 102,224 rows); `YYYY-MM-DD HH:MM:SS` = naive IST (`app`). |
| source_system | text | 2 | 0 | `app` / `legacy_pos`. Identifies the timestamp format exactly. |
| status | text | 3 | 0 | `DELIVERED`, `CANCELLED`, `REFUNDED` (refund rows). |
| gmv | number | 105,242 | 0 | Basket value, INR. Negative on refund rows. About ₹1 on test orders. |
| discount | number | 5,120 | 0 | Promo discount, INR. 15% capped at ₹75. |
| delivery_fee | number | 3 | 0 | ₹15 (day), ₹25 (night, control), ₹0 (night, free-delivery arm). |
| promo_code | text | 2 | 280,899 | `SAVE15`, `NIGHT15`. Blank = no promo, and the discount is then 0. |
| promised_minutes | int | 2 | 0 | 10 (day), 15 (night). |
| delivered_minutes | number | 24 | 18,921 | Actual delivery time. Blank on cancelled orders and refund rows. |
| is_test | bool | 2 | 0 | QA flag. |

### Dimensions

| Table | Rows | Columns | Notes |
|---|---|---|---|
| customers.csv | 42,000 | customer_id, city, signup_date | 1,598 customers never placed a valid order; they stay in experiment denominators. |
| experiment_assignment.csv | 42,000 | customer_id, experiment_group (`free_delivery`/`control`), assigned_at (2026-09-28 for everyone) | 21,098 / 20,902 |
| stores.csv | 28 | store_id, city, night_enabled | 16 stores are night-enabled (4 per city). |
| riders.csv | 240 | rider_id, city | |
| cost_sheet.json | | gross_margin_on_goods 0.22, packaging_cost_per_order 7, night_store_cost_per_store_per_night_inr 2300 | |
| cost_rider_by_hour.csv | 24 | hour, rider_cost_per_order | ₹58 at 00–03, ₹42 at 04, 05, 22, 23, ₹34 otherwise. |

## Official definitions (from `questions.md`)

| Term | Definition used |
|---|---|
| Night | IST hour in [0, 4), i.e. 00:00:00 to 03:59:59. |
| Since launch | IST timestamp ≥ 2026-09-28 00:00:00 (weeks 9–16, 56 nights). |
| Week | Week 1 starts Monday 2026-08-03. Launch is week 9 and the data ends 2026-11-22 (week 16). |
| Delivered order | status DELIVERED, after removing duplicates and tests. |
| Net revenue | 22% × (GMV − discount) + delivery fee. |
| Contribution margin (CM) | Net revenue − rider cost(IST hour) − ₹7 packaging − allocated night store cost. |
| Night store cost | ₹2,300 per night-enabled store per night since launch, spread over that store-night's delivered orders. |
| On-time | delivered_minutes ≤ promised_minutes. |
| Net GMV | GMV − refunds, with refunds attributed to the parent order. |
| Repeat rate (night) | Share of night customers since launch with ≥ 2 delivered night orders. |
| Experiment metric | Night delivered orders per **assigned** user (all 42,000, zero-order users included). |

## Processed tables (`data/processed/`, rebuilt by `python run_all.py`)

| Table | Grain | Key columns added |
|---|---|---|
| orders_clean.parquet | 1 row per real order (delivered + cancelled): 325,642 | order_ts_ist, ts_was_utc, order_date, hour_ist, hour_band, is_night, period, is_post_launch, week_num, city (canonical), on_time, refund_amount, is_refunded, experiment_group, night_enabled_store, is_gmv_outlier, raw_row_id |
| refunds_clean.parquet | 1 row per refund: 10,005 | parent_order_id, refund_amount (positive), refund_ts_ist, parent_order_ts_ist |
| excluded_rows.parquet | every removed raw row: 4,602 | exclusion_reason (`duplicate_order` 3,579, `duplicate_refund` 123, `test_order` 900) |
| order_economics.parquet | 1 row per delivered order: 316,981 | net_goods_value, goods_margin, net_revenue, rider_cost, packaging_cost, variable_cm, store_cost_alloc, cm, cm_refund_margin, cm_refund_full, net_gmv |
| store_nights.parquet | 16 stores × 56 nights = 896 | n_orders, store_cost, alloc_per_order, unabsorbed_cost (store-nights with zero orders) |
| store_night_pnl.parquet | 896 | revenue, variable_cm, cm per store-night |
| experiment_users.parquet | 42,000 users | outcomes per assigned user (pre/post, night/day) |
| order_totals.parquet (`dashboard/data/`, published) | 38 tables of group totals, at least 10 orders per group | grouping, the columns it is split by, orders, sums, sums of squares |
| customer_counts.parquet (`dashboard/data/`, published) | customers per window, period and split, at least 10 | customers, repeat_customers, orders |
| zippto.duckdb | database | raw table, the SQL-only cleaning views (`sql/01_clean_orders.sql`) and the semantic views (`sql/02_semantic_views.sql`) |

Every raw row can be traced: 325,642 + 10,005 + 4,602 = 340,249, asserted in the pipeline and in `tests/test_cleaning.py::test_every_raw_row_accounted_for`.
