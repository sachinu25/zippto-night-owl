# The 12 business questions: answer table

All numbers are produced by the SQL below, run on DuckDB against views that rebuild the cleaned population **directly from the raw table** (`sql/01_clean_orders.sql`). They are reconciled against an independent pandas pipeline: **27/27 checks match** (`reports/tables/reconciliation.csv`).

Definitions: Night = 00:00-03:59:59 IST; since launch = IST >= 2026-09-28 00:00; cleaned delivered orders; refunds linked by order_id to the parent order. Amounts in INR.

| # | Question | Answer | SQL |
|---|---|---|---|
| 1 | How many delivered orders are there after cleaning (all 16 weeks)? | **316,981** | [`q01_delivered_orders.sql`](../sql/questions/q01_delivered_orders.sql) |
| 2 | Net GMV (GMV minus refunds) by city since launch, ranked | **1. Bengaluru: INR 32,123,771.74; 2. Mumbai: INR 29,164,027.49; 3. Gurugram: INR 17,017,372.66; 4. Hyderabad: INR 16,815,852.52** | [`q02_net_gmv_by_city.sql`](../sql/questions/q02_net_gmv_by_city.sql) |
| 3 | Share of orders since launch that are night orders (%) | **16.89% (29,343 of 173,726 orders)** | [`q03_night_share.sql`](../sql/questions/q03_night_share.sql) |
| 4 | Average order value (GMV) of night vs day orders since launch | **Night INR 475.08; Day INR 575.30** | [`q04_aov_night_day.sql`](../sql/questions/q04_aov_night_day.sql) |
| 5 | On-time % (delivered within promised minutes), night vs day, since launch | **Night 80.31%; Day 66.58%** | [`q05_on_time.sql`](../sql/questions/q05_on_time.sql) |
| 6 | Contribution margin per order, night vs day, since launch | **Night INR -21.52/order (total INR -631,513); Day INR 97.17/order (total INR 14,030,314)** | [`q06_cm_per_order.sql`](../sql/questions/q06_cm_per_order.sql) |
| 7 | Which city has the most negative contribution margin per night order? | **Hyderabad (INR -52.14/night order); Hyderabad -52.14, Gurugram -50.65, Mumbai -9.41, Bengaluru -1.77** | [`q07_city_worst_night_cm.sql`](../sql/questions/q07_city_worst_night_cm.sql) |
| 8 | Night repeat rate: of customers with a night order since launch, % with 2+ night orders | **85.72% (7,687 of 8,968)** | [`q08_night_repeat_rate.sql`](../sql/questions/q08_night_repeat_rate.sql) |
| 9 | Refund rate (refunded GMV as % of GMV), night vs day, since launch | **Night 2.72%; Day 1.81%** | [`q09_refund_rate.sql`](../sql/questions/q09_refund_rate.sql) |
| 10 | How many duplicate order rows were removed? | **3,702 (3,579 order rows + 123 refund rows)** | [`q10_duplicates_removed.sql`](../sql/questions/q10_duplicates_removed.sql) |
| 11 | How many raw rows have timestamps stamped in UTC? | **102,224 (all legacy_pos rows)** | [`q11_utc_rows.sql`](../sql/questions/q11_utc_rows.sql) |
| 12 | Experiment: night orders per assigned user, free-delivery vs control, since launch, % lift | **Free delivery 0.7467 (15,754 / 21,098); Control 0.6501 (13,589 / 20,902); lift +14.85%** | [`q12_experiment_night_orders.sql`](../sql/questions/q12_experiment_night_orders.sql) |

## Q1. How many delivered orders are there after cleaning (all 16 weeks)?

**Answer:** 316,981

**Method:** Raw rows -> drop 10,128 refund rows (kept as a linked refunds table) -> drop 3,579 duplicate order rows (same order_id) -> drop 900 test orders -> keep status DELIVERED (drop 8,661 cancelled).

**Business interpretation:** The clean base is ~7% smaller than the raw file; every metric below uses it.

**Query output:**

|   delivered_orders |
|-------------------:|
|             316981 |

```sql
-- Q1. Cleaned delivered orders, all 16 weeks
SELECT COUNT(*) AS delivered_orders
FROM sql_delivered;
```

## Q2. Net GMV (GMV minus refunds) by city since launch, ranked

**Answer:** 1. Bengaluru: INR 32,123,771.74; 2. Mumbai: INR 29,164,027.49; 3. Gurugram: INR 17,017,372.66; 4. Hyderabad: INR 16,815,852.52

**Method:** Delivered orders with IST time >= 2026-09-28 00:00; refunds linked by order_id to the parent order and attributed to the parent's date/city.

**Business interpretation:** Bengaluru and Mumbai carry ~65% of net GMV; Gurugram and Hyderabad are about half their size.

**Query output:**

| city      |           gmv |     refunds |       net_gmv |   rank |
|:----------|--------------:|------------:|--------------:|-------:|
| Bengaluru | 32768928.7000 | 645156.9600 | 32123771.7400 |      1 |
| Mumbai    | 29750190.0000 | 586162.5100 | 29164027.4900 |      2 |
| Gurugram  | 17351666.9200 | 334294.2600 | 17017372.6600 |      3 |
| Hyderabad | 17133019.8200 | 317167.3000 | 16815852.5200 |      4 |

```sql
-- Q2. Net GMV (GMV - refunds) by city since launch, ranked.
-- Refunds are attributed to the PARENT order (its IST time and city).
SELECT
    city,
    ROUND(SUM(gmv), 2)                      AS gmv,
    ROUND(SUM(refund_amount), 2)            AS refunds,
    ROUND(SUM(gmv) - SUM(refund_amount), 2) AS net_gmv,
    RANK() OVER (ORDER BY SUM(gmv) - SUM(refund_amount) DESC) AS rank
FROM sql_delivered
WHERE is_post_launch
GROUP BY city
ORDER BY net_gmv DESC;
```

## Q3. Share of orders since launch that are night orders (%)

**Answer:** 16.89% (29,343 of 173,726 orders)

**Method:** Night = IST hour in [00:00, 04:00). Denominator = all cleaned delivered orders since launch.

**Business interpretation:** Night is a meaningful ~1 in 6 orders, i.e. not a niche - but see margin.

**Query output:**

|   night_orders |   all_orders |   night_share_pct |
|---------------:|-------------:|------------------:|
|     29343.0000 |  173726.0000 |           16.8900 |

```sql
-- Q3. Share of (delivered) orders since launch that are night orders
SELECT
    COUNT(*) FILTER (WHERE is_night)                         AS night_orders,
    COUNT(*)                                                 AS all_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 2) AS night_share_pct
FROM sql_delivered
WHERE is_post_launch;
```

## Q4. Average order value (GMV) of night vs day orders since launch

**Answer:** Night INR 475.08; Day INR 575.30

**Method:** Mean GMV per cleaned delivered order (GMV is pre-discount, pre-refund).

**Business interpretation:** Night baskets are ~INR 100 (17%) smaller: less margin to cover a costlier rider and a fixed store cost.

**Query output:**

| period   |   orders |   aov_gmv |
|:---------|---------:|----------:|
| Night    |    29343 |  475.0800 |
| Day      |   144383 |  575.3000 |

```sql
-- Q4. Average order value (GMV) of night vs day orders since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*)                                       AS orders,
    ROUND(AVG(gmv), 2)                             AS aov_gmv
FROM sql_delivered
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;
```

## Q5. On-time % (delivered within promised minutes), night vs day, since launch

**Answer:** Night 80.31%; Day 66.58%

**Method:** on_time = delivered_minutes <= promised_minutes. Night promise is 15 min, day promise is 10 min.

**Business interpretation:** Night looks better only because its promise is 5 minutes looser; service is not the problem.

**Query output:**

| period   |   orders |   on_time_pct |   promised_minutes |
|:---------|---------:|--------------:|-------------------:|
| Night    |    29343 |       80.3100 |            15.0000 |
| Day      |   144383 |       66.5800 |            10.0000 |

```sql
-- Q5. On-time % (delivered_minutes <= promised_minutes), night vs day, since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END        AS period,
    COUNT(*)                                              AS orders,
    ROUND(100.0 * AVG(CASE WHEN on_time THEN 1 ELSE 0 END), 2) AS on_time_pct,
    MAX(promised_minutes)                                 AS promised_minutes
FROM sql_delivered
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;
```

## Q6. Contribution margin per order, night vs day, since launch

**Answer:** Night INR -21.52/order (total INR -631,513); Day INR 97.17/order (total INR 14,030,314)

**Method:** CM = 22%*(GMV-discount) + delivery fee - rider cost (by IST hour) - INR 7 packaging - night store cost. Night store cost = 16 night-enabled stores x 56 nights x INR 2,300 = INR 2,060,800 (store-night grid; zero-order store-nights would be included - none occur after cleaning). Refunds are not deducted (official definition); refund-adjusted sensitivity in the report.

**Business interpretation:** Each night order loses ~INR 22 while each day order earns ~INR 97: nights are margin-negative after store cost.

**Query output:**

| period   |   orders |   net_revenue_per_order |   rider_cost_per_order |   packaging_per_order |   store_cost_per_order |      total_cm |   cm_per_order |
|:---------|---------:|------------------------:|-----------------------:|----------------------:|-----------------------:|--------------:|---------------:|
| Night    |    29343 |                113.7100 |                58.0000 |                7.0000 |                70.2300 |  -631513.4300 |       -21.5200 |
| Day      |   144383 |                138.9900 |                34.8100 |                7.0000 |                 0.0000 | 14030313.7600 |        97.1700 |

```sql
-- Q6. Contribution margin per order, night vs day, since launch.
-- CM = 22%*(GMV-discount) + delivery fee - rider cost(hour) - packaging - night store cost.
-- Night store cost = the FULL cost sheet amount (night-enabled stores x nights x INR 2,300),
-- i.e. it includes store-nights that had zero orders.
WITH o AS (
    SELECT CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
           COUNT(*)            AS orders,
           SUM(net_revenue)    AS net_revenue,
           SUM(rider_cost)     AS rider_cost,
           SUM(packaging_cost) AS packaging_cost,
           SUM(variable_cm)    AS variable_cm
    FROM sql_order_econ
    WHERE is_post_launch
    GROUP BY 1
), s AS (
    SELECT SUM(store_cost) AS total_store_cost,
           SUM(CASE WHEN n_orders = 0 THEN store_cost ELSE 0 END) AS zero_order_night_cost
    FROM sql_store_nights
)
SELECT
    o.period,
    o.orders,
    ROUND(o.net_revenue / o.orders, 2)                                   AS net_revenue_per_order,
    ROUND(o.rider_cost / o.orders, 2)                                    AS rider_cost_per_order,
    ROUND(o.packaging_cost / o.orders, 2)                                AS packaging_per_order,
    ROUND(CASE WHEN o.period = 'Night' THEN s.total_store_cost ELSE 0 END / o.orders, 2) AS store_cost_per_order,
    ROUND((o.variable_cm - CASE WHEN o.period = 'Night' THEN s.total_store_cost ELSE 0 END), 2) AS total_cm,
    ROUND((o.variable_cm - CASE WHEN o.period = 'Night' THEN s.total_store_cost ELSE 0 END) / o.orders, 2) AS cm_per_order
FROM o CROSS JOIN s
ORDER BY o.period DESC;
```

## Q7. Which city has the most negative contribution margin per night order?

**Answer:** Hyderabad (INR -52.14/night order); Hyderabad -52.14, Gurugram -50.65, Mumbai -9.41, Bengaluru -1.77

**Method:** Per city: (sum of night variable CM - the city's full night store cost) / night orders, since launch.

**Business interpretation:** Hyderabad (and Gurugram, almost tied) lose ~INR 50 per night order: same fixed cost, half Bengaluru's volume.

**Query output:**

| city      |   night_orders |   variable_cm_per_order |   store_cost_per_order |   zero_order_nights |   night_cm_total |   night_cm_per_order |   rank_most_negative |
|:----------|---------------:|------------------------:|-----------------------:|--------------------:|-----------------:|---------------------:|---------------------:|
| Hyderabad |           5061 |                 49.6500 |               101.8000 |                   0 |     -263896.1700 |             -52.1400 |                    1 |
| Gurugram  |           5239 |                 47.6800 |                98.3400 |                   0 |     -265379.9500 |             -50.6500 |                    2 |
| Mumbai    |           8973 |                 48.0100 |                57.4200 |                   0 |      -84421.5800 |              -9.4100 |                    3 |
| Bengaluru |          10070 |                 49.3900 |                51.1600 |                   0 |      -17815.7200 |              -1.7700 |                    4 |

```sql
-- Q7. City with the most negative contribution margin per NIGHT order (since launch)
WITH o AS (
    SELECT city, COUNT(*) AS night_orders, SUM(variable_cm) AS variable_cm
    FROM sql_order_econ
    WHERE is_post_launch AND is_night
    GROUP BY city
), s AS (
    SELECT city, SUM(store_cost) AS store_cost,
           COUNT(*) FILTER (WHERE n_orders = 0) AS zero_order_nights
    FROM sql_store_nights GROUP BY city
)
SELECT
    o.city,
    o.night_orders,
    ROUND(o.variable_cm / o.night_orders, 2)                      AS variable_cm_per_order,
    ROUND(s.store_cost / o.night_orders, 2)                       AS store_cost_per_order,
    s.zero_order_nights,
    ROUND(o.variable_cm - s.store_cost, 2)                        AS night_cm_total,
    ROUND((o.variable_cm - s.store_cost) / o.night_orders, 2)     AS night_cm_per_order,
    RANK() OVER (ORDER BY (o.variable_cm - s.store_cost) / o.night_orders) AS rank_most_negative
FROM o JOIN s USING (city)
ORDER BY night_cm_per_order;
```

## Q8. Night repeat rate: of customers with a night order since launch, % with 2+ night orders

**Answer:** 85.72% (7,687 of 8,968)

**Method:** Customers with >=1 cleaned delivered night order since launch; numerator = those with >=2 night orders.

**Business interpretation:** Night users who try it come back - the habit exists among adopters (but see experiment: fee waiver does not create it).

**Query output:**

|   night_customers |   repeat_night_customers |   night_repeat_rate_pct |
|------------------:|-------------------------:|------------------------:|
|         8968.0000 |                7687.0000 |                 85.7200 |

```sql
-- Q8. Night repeat rate: of customers with >=1 night order since launch, % with >=2 night orders
WITH c AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM sql_delivered
    WHERE is_post_launch AND is_night
    GROUP BY customer_id
)
SELECT
    COUNT(*)                                             AS night_customers,
    COUNT(*) FILTER (WHERE night_orders >= 2)            AS repeat_night_customers,
    ROUND(100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*), 2) AS night_repeat_rate_pct
FROM c;
```

## Q9. Refund rate (refunded GMV as % of GMV), night vs day, since launch

**Answer:** Night 2.72%; Day 1.81%

**Method:** Sum of refund amounts linked to the parent order / sum of parent GMV, split by the PARENT order's night flag.

**Business interpretation:** Night refunds run ~50% higher than day (2.7% vs 1.8% of GMV) - a quality/fulfilment cost at night.

**Query output:**

| period   |           gmv |   refunded_gmv |   refund_rate_pct |   refunded_orders |   refunded_order_pct |
|:---------|--------------:|---------------:|------------------:|------------------:|---------------------:|
| Night    | 13940154.2600 |    378998.2800 |            2.7200 |              1357 |               4.6200 |
| Day      | 83063651.1800 |   1503782.7500 |            1.8100 |              4320 |               2.9900 |

```sql
-- Q9. Refund rate = refunded GMV / GMV, night vs day, since launch (refunds linked by order_id)
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END            AS period,
    ROUND(SUM(gmv), 2)                                         AS gmv,
    ROUND(SUM(refund_amount), 2)                               AS refunded_gmv,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2)            AS refund_rate_pct,
    COUNT(*) FILTER (WHERE refund_amount > 0)                  AS refunded_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE refund_amount > 0) / COUNT(*), 2) AS refunded_order_pct
FROM sql_delivered
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;
```

## Q10. How many duplicate order rows were removed?

**Answer:** 3,702 (3,579 order rows + 123 refund rows)

**Method:** Rows sharing an order_id (verified identical after IST conversion + city normalisation); first kept. 3,579 order rows + 123 refund rows. Only 1,133 are byte-identical; the rest are UTC/IST re-sends.

**Business interpretation:** A naive exact-row dedupe would have left ~2,570 duplicates in and overstated orders and GMV.

**Query output:**

|   raw_rows |   distinct_order_ids |   duplicate_rows_removed |   duplicate_order_rows |   duplicate_refund_rows |   byte_identical_duplicates |
|-----------:|---------------------:|-------------------------:|-----------------------:|------------------------:|----------------------------:|
|     340249 |               336547 |                     3702 |                   3579 |                     123 |                        1133 |

```sql
-- Q10. Duplicate order rows removed (same order_id, raw file)
SELECT
    COUNT(*)                                                 AS raw_rows,
    COUNT(DISTINCT order_id)                                 AS distinct_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id)                      AS duplicate_rows_removed,
    COUNT(*) FILTER (WHERE status <> 'REFUNDED')
      - COUNT(DISTINCT order_id) FILTER (WHERE status <> 'REFUNDED') AS duplicate_order_rows,
    COUNT(*) FILTER (WHERE status = 'REFUNDED')
      - COUNT(DISTINCT order_id) FILTER (WHERE status = 'REFUNDED')  AS duplicate_refund_rows,
    (SELECT COUNT(*) FROM (SELECT * EXCLUDE (raw_row_id) FROM orders_raw)) -
    (SELECT COUNT(*) FROM (SELECT DISTINCT * EXCLUDE (raw_row_id) FROM orders_raw)) AS byte_identical_duplicates
FROM orders_raw;
```

## Q11. How many raw rows have timestamps stamped in UTC?

**Answer:** 102,224 (all legacy_pos rows)

**Method:** Raw created_at in ISO-8601 'Z' format (all and only source_system = legacy_pos). Converted +05:30 to IST.

**Business interpretation:** 30% of rows are UTC: without conversion 17,710 rows flip night/day and fake 'night' demand appears pre-launch.

**Query output:**

| source_system   |   raw_rows |   utc_rows |
|:----------------|-----------:|-----------:|
| app             |     238025 |          0 |
| legacy_pos      |     102224 |     102224 |
| nan             |     340249 |     102224 |

```sql
-- Q11. Raw rows whose timestamp is stamped in UTC (ISO-8601 with 'Z' suffix)
SELECT
    source_system,
    COUNT(*)                                          AS raw_rows,
    COUNT(*) FILTER (WHERE created_at LIKE '%Z')      AS utc_rows
FROM orders_raw
GROUP BY ROLLUP (source_system)
ORDER BY source_system NULLS LAST;
```

## Q12. Experiment: night orders per assigned user, free-delivery vs control, since launch, % lift

**Answer:** Free delivery 0.7467 (15,754 / 21,098); Control 0.6501 (13,589 / 20,902); lift +14.85%

**Method:** ITT: all 42,000 assigned users in the denominator (zero-order users included); numerator = cleaned delivered night orders since launch.

**Business interpretation:** Free delivery lifts night orders ~15% (95% CI ~10-20%), but the lift decays from ~32% in weeks 9-10 to ~4% in weeks 15-16.

**Query output:**

| experiment_group   |   assigned_users |   night_orders |   night_orders_per_user |   lift_pct_vs_control |
|:-------------------|-----------------:|---------------:|------------------------:|----------------------:|
| free_delivery      |            21098 |     15754.0000 |                  0.7467 |               14.8500 |
| control            |            20902 |     13589.0000 |                  0.6501 |               14.8500 |

```sql
-- Q12. Night orders per ASSIGNED user since launch, free_delivery vs control, % lift.
-- Denominator = every assigned customer (incl. those with zero orders) -> intention-to-treat.
WITH u AS (
    SELECT a.customer_id, a.experiment_group,
           COUNT(d.order_id) AS night_orders
    FROM experiment_assignment a
    LEFT JOIN sql_delivered d
           ON d.customer_id = a.customer_id AND d.is_night AND d.is_post_launch
    GROUP BY 1, 2
), g AS (
    SELECT experiment_group, COUNT(*) AS assigned_users, SUM(night_orders) AS night_orders,
           SUM(night_orders) * 1.0 / COUNT(*) AS night_orders_per_user
    FROM u GROUP BY 1
)
SELECT g.experiment_group, g.assigned_users, g.night_orders,
       ROUND(g.night_orders_per_user, 4) AS night_orders_per_user,
       ROUND(100.0 * (t.night_orders_per_user / c.night_orders_per_user - 1), 2) AS lift_pct_vs_control
FROM g
CROSS JOIN (SELECT night_orders_per_user FROM g WHERE experiment_group = 'free_delivery') t
CROSS JOIN (SELECT night_orders_per_user FROM g WHERE experiment_group = 'control') c
ORDER BY g.experiment_group DESC;
```
