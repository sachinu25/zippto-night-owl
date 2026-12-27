-- =====================================================================
-- 01_clean_orders.sql  --  SQL-only cleaning path (DuckDB)
-- Rebuilds the cleaned population directly from the RAW table
-- `orders_raw` (all columns VARCHAR, exactly as in orders.csv), so the
-- 12 answers can be reproduced independently of the pandas pipeline.
-- =====================================================================

-- Step 1+2: timestamps -> IST, city spellings -> canonical
CREATE OR REPLACE VIEW sql_orders_parsed AS
SELECT
    r.*,
    (r.created_at LIKE '%Z')                                       AS ts_was_utc,
    CASE WHEN r.created_at LIKE '%Z'
         THEN strptime(r.created_at, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL 330 MINUTE   -- UTC -> IST (+05:30)
         ELSE strptime(r.created_at, '%Y-%m-%d %H:%M:%S')                          -- already IST
    END                                                            AS order_ts_ist,
    CASE lower(trim(r.city))
         WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
         WHEN 'mumbai'    THEN 'Mumbai'    WHEN 'bombay'    THEN 'Mumbai'
         WHEN 'gurugram'  THEN 'Gurugram'  WHEN 'gurgaon'   THEN 'Gurugram'
         WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd'       THEN 'Hyderabad'
    END                                                            AS city_clean,
    CAST(r.gmv AS DOUBLE)                                          AS gmv_num
FROM orders_raw r;

-- Step 3: duplicates (same order_id; keep first raw row)
CREATE OR REPLACE VIEW sql_orders_dedup AS
SELECT * EXCLUDE (rn) FROM (
    SELECT p.*, row_number() OVER (PARTITION BY order_id ORDER BY raw_row_id) AS rn
    FROM sql_orders_parsed p
) WHERE rn = 1;

-- Step 4: refunds = separate negative rows, linked to parent by order_id minus '-R'
CREATE OR REPLACE VIEW sql_refunds AS
SELECT
    replace(order_id, '-R', '')  AS parent_order_id,
    -gmv_num                     AS refund_amount,
    order_ts_ist                 AS refund_ts_ist
FROM sql_orders_dedup
WHERE status = 'REFUNDED';

-- Step 5: real orders (no refunds, no test orders)
CREATE OR REPLACE VIEW sql_orders AS
SELECT
    d.order_id, d.customer_id, d.store_id, d.rider_id,
    d.city_clean                                   AS city,
    d.order_ts_ist,
    CAST(d.order_ts_ist AS DATE)                   AS order_date,
    hour(d.order_ts_ist)                           AS hour_ist,
    hour(d.order_ts_ist) < 4                       AS is_night,          -- 00:00:00 .. 03:59:59 IST
    d.order_ts_ist >= TIMESTAMP '2026-09-28 00:00:00' AS is_post_launch,
    CAST(floor(date_diff('day', DATE '2026-08-03', CAST(d.order_ts_ist AS DATE)) / 7) AS INTEGER) + 1 AS week_num,
    d.status,
    d.gmv_num                                      AS gmv,
    CAST(d.discount AS DOUBLE)                     AS discount,
    CAST(d.delivery_fee AS DOUBLE)                 AS delivery_fee,
    d.promo_code,
    CAST(d.promised_minutes AS DOUBLE)             AS promised_minutes,
    TRY_CAST(NULLIF(d.delivered_minutes, '') AS DOUBLE) AS delivered_minutes
FROM sql_orders_dedup d
WHERE d.status <> 'REFUNDED'
  AND lower(d.is_test) <> 'true'
  AND d.customer_id <> 'C_TEST_QA'
  AND d.order_id NOT LIKE 'T%';

-- Primary population: cleaned DELIVERED orders, refund amount attached by order_id
CREATE OR REPLACE VIEW sql_delivered AS
SELECT
    o.*,
    COALESCE(rf.refund_amount, 0)                  AS refund_amount,
    (o.delivered_minutes <= o.promised_minutes)    AS on_time
FROM sql_orders o
LEFT JOIN (SELECT parent_order_id, SUM(refund_amount) AS refund_amount
           FROM sql_refunds GROUP BY 1) rf
       ON rf.parent_order_id = o.order_id
WHERE o.status = 'DELIVERED';

-- Store-night grid: every night-enabled store x every night since launch (incl. zero-order nights)
CREATE OR REPLACE VIEW sql_store_nights AS
SELECT
    s.store_id, s.city,
    CAST(n.night_date AS DATE)                     AS night_date,
    COALESCE(c.n_orders, 0)                        AS n_orders,
    (SELECT night_store_cost FROM cost_params)     AS store_cost
FROM stores s
CROSS JOIN generate_series(TIMESTAMP '2026-09-28', TIMESTAMP '2026-11-22', INTERVAL 1 DAY) AS n(night_date)
LEFT JOIN (SELECT store_id, order_date, COUNT(*) AS n_orders
           FROM sql_delivered WHERE is_night AND is_post_launch
           GROUP BY 1, 2) c
       ON c.store_id = s.store_id AND c.order_date = CAST(n.night_date AS DATE)
WHERE s.night_enabled;

-- Order-level economics, computed purely from cost tables
CREATE OR REPLACE VIEW sql_order_econ AS
SELECT
    d.*,
    p.gross_margin * (d.gmv - d.discount) + d.delivery_fee                       AS net_revenue,
    rc.rider_cost_per_order                                                      AS rider_cost,
    p.packaging_cost                                                             AS packaging_cost,
    p.gross_margin * (d.gmv - d.discount) + d.delivery_fee
        - rc.rider_cost_per_order - p.packaging_cost                             AS variable_cm,
    CASE WHEN d.is_night AND d.is_post_launch THEN sn.store_cost / sn.n_orders ELSE 0 END AS store_cost_alloc
FROM sql_delivered d
CROSS JOIN cost_params p
JOIN cost_rider_by_hour rc ON rc.hour = d.hour_ist
LEFT JOIN sql_store_nights sn ON sn.store_id = d.store_id AND sn.night_date = d.order_date;
