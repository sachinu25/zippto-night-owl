# Data audit: what was wrong, what we did, and what it changes

The raw data is never modified. The pipeline (`src/cleaning/pipeline.py`) logs every step to `reports/data_quality/audit_log.csv` (37 entries: rows affected, detection logic, action, rows before and after, and the reason). A second, independent cleaning path written only in SQL (`sql/01_clean_orders.sql`) rebuilds the same tables from the raw CSV. All 27 answer checks agree between the two paths (`reports/tables/reconciliation.csv`).

**Row accounting:** 340,249 raw rows = 316,981 delivered + 8,661 cancelled + 10,005 refunds + 4,602 excluded (3,579 duplicate orders, 123 duplicate refunds, 900 test orders). No row is dropped silently; every excluded row is kept with its reason in `data/processed/excluded_rows.parquet`.

## Issues found and actions taken

| # | Issue | Rows | How detected | Action | Why it matters |
|---|---|---|---|---|---|
| 1 | **Mixed UTC and IST timestamps** | 102,224 | `created_at` ends in `Z`. This is true for all `legacy_pos` rows and only those (0 mismatches). | Converted UTC → IST (+5:30), letting the date roll over. | Night and launch are defined in IST. Without the fix, 17,710 rows switch between night and day and 201 rows cross the launch boundary. |
| 2 | Inconsistent city spellings | 102,359 | Raw value not in the canonical set; 13 spellings found. | strip + lowercase + alias map (Bombay→Mumbai, BLR/Bangalore→Bengaluru, Gurgaon→Gurugram, Hyd→Hyderabad). 0 unmappable values; order city = store city on 100% of rows. | Otherwise city P&L splits into 13 buckets. |
| 3 | **Refunds stored as negative order rows** | 10,128 (10,005 after dedupe) | status REFUNDED, gmv < 0 and `-R` suffix. The three markers agree on every row. | Moved to a refund table and linked to the parent order. The refund amount is stored as a positive number on the parent order. | Refund rows are not orders. A refund row is timestamped exactly 6 hours after its parent (min = max = 6h), so classifying refunds by their own timestamp would move them into the wrong period. |
| 4 | **Duplicate orders** | 3,579 orders + 123 refunds = **3,702** | Same `order_id`. Every group was verified identical on all business fields after IST conversion and city normalisation (0 conflicting groups). | Kept the first row (lowest raw row id); the rest go to the excluded table. | Only 1,133 of them are byte-identical. The other 2,569 are the same order re-sent with a UTC timestamp and/or a different city spelling, so a naive `DISTINCT *` misses them. |
| 5 | Test orders | 900 (917 before dedupe) | `is_test`, customer `C_TEST_QA` and the `T` prefix all agree; GMV ≈ ₹1. | Excluded. | QA traffic is not demand. |
| 6 | Cancelled orders | 8,661 | status | Kept in `orders_clean` but excluded from delivered metrics and economics. | The questions count delivered orders. A sensitivity check including cancelled orders is in the experiment readout (+15.22% vs +14.85%). |
| 7 | Missing `delivered_minutes` | 18,921 | blank | Blank only on cancelled orders and refund rows (0 delivered rows missing it). | Structural missingness, not an error. |
| 8 | Blank `promo_code` | 267,070 clean rows | blank | Kept as "no promo"; the discount is 0 on every such row. | Valid business state. |
| 9 | GMV outliers (> Q3 + 3·IQR = ₹1,647.50, max ₹4,088) | 1,662 | IQR rule | **Flagged, kept** (`is_gmv_outlier`). | The tail is smooth and plausible for grocery baskets. The sensitivity check below shows they don't change any conclusion. |

**Validation checks that found nothing** (all logged with a count of 0):
- invalid statuses
- missing mandatory fields
- negative or invalid amounts
- discount above the 15%/₹75 cap
- delivery time ≤ 0 or > 60 minutes
- refunds without a parent, refunds above the parent's GMV, refunds of non-delivered orders, more than one refund per order
- broken customer, store or rider references
- customer or rider city ≠ order city
- orders from unassigned customers
- timestamps outside the 16-week window or before signup
- night orders before launch or at non-night stores (after the IST fix)
- fee-policy violations (day ₹15; night ₹25 control / ₹0 free)
- `NIGHT15` used outside the night window

## How much cleaning changes the answer (`reports/tables/cleaning_impact.csv`)

| Scenario | Delivered rows | Night orders since launch | Night share | Night CM / order | Fake pre-launch night orders |
|---|---|---|---|---|---|
| Naive: raw DELIVERED, no UTC fix, duplicates and tests kept | 321,328 | 24,154 | 13.73% | **−₹33.33** | 3,490 |
| UTC fixed only | 321,328 | 29,752 | 16.90% | −₹20.82 | 0 |
| UTC fixed + deduplicated | 317,851 | 29,422 | 16.89% | −₹21.61 | 0 |
| **Fully cleaned** | **316,981** | **29,343** | **16.89%** | **−₹21.52** | 0 |
| Alternative: exact-row dedupe only (misses UTC/IST twins) | 319,394 | 29,565 | 16.89% | −₹20.99 | 0 |

The timezone fix matters most. Without it:
- about 5,200 real night orders disappear;
- 3,490 "night orders" appear before night delivery even existed;
- night losses look 55% worse than they are.

A reviewer can catch the naive approach by checking that night orders exist before launch.

**Sanity check:** after conversion, 1,473 raw rows still fall in night hours before launch. All 1,473 are refund rows: they are stamped 6 hours after an evening order. Real pre-launch night orders: 0.

## Outlier sensitivity

| | Night CM / order | Night AOV | Day CM / order |
|---|---|---|---|
| All delivered orders (headline) | −₹21.52 | ₹475.08 | ₹97.17 |
| Excluding the 806 since-launch GMV outliers | −₹22.04 | ₹473.12 | ₹95.61 |

No conclusion changes. The store bill is fixed, so it is spread over the remaining orders. (`reports/tables/econ_outlier_sensitivity.csv`)

## Refund treatment (sensitivity, `reports/tables/econ_refund_sensitivity.csv`)

The official CM definition does not deduct refunds, so the headline follows it. Two alternatives:

| | Official | Refund reverses the 22% margin | Refund fully written off |
|---|---|---|---|
| Night CM / order | −₹21.52 | −₹24.36 | −₹34.44 |
| Day CM / order | ₹97.17 | ₹94.88 | ₹86.76 |

The night refund rate (2.72% of GMV) is higher than the day rate (1.81%), so any refund treatment widens the night loss.

## Assumptions (stated, not hidden)

1. A `Z` suffix means UTC. Confirmed by the perfect overlap with `legacy_pos` and by the fact that no night orders exist before launch after conversion.
2. Duplicates are re-sends, not separate purchases: every group is identical on every business field.
3. Refunds belong to the parent order's time, city and experiment arm.
4. "Since launch" covers 56 nights (28 Sep – 22 Nov). Every night-enabled store is charged for every night, whether or not it had orders. Zero-order store-nights: 0 occurred, but the store-night grid would charge them (see `tests/test_economics.py::test_zero_order_store_nights_are_charged`).
5. Cancelled orders earn no revenue and incur no costs (the cost sheet gives no cancellation cost).
