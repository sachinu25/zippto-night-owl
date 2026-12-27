-- =====================================================================
-- 02_semantic_views.sql -- validated semantic layer (dashboard + AI assistant)
-- Built on the pandas-cleaned tables (reconciled against sql_* views in tests).
-- =====================================================================

-- One row per cleaned DELIVERED order with full unit economics (INR)
CREATE OR REPLACE VIEW v_orders AS
SELECT order_id, customer_id, store_id, rider_id, city, order_ts_ist, order_date, hour_ist, hour_band,
       period, is_night, is_post_launch, week_num, experiment_group, promo_code,
       gmv, discount, delivery_fee, refund_amount, net_gmv, goods_margin, net_revenue,
       rider_cost, packaging_cost, variable_cm, store_cost_alloc, cm,
       promised_minutes, delivered_minutes, on_time, is_refunded, signup_date
FROM order_economics;

-- One row per night-enabled store x night since launch (zero-order nights included)
CREATE OR REPLACE VIEW v_store_nights AS
SELECT store_id, city, night_date, week_num, weekday, n_orders, gmv, store_cost, cost_per_order, unabsorbed_cost
FROM store_nights;

-- Night P&L by city since launch, with the FULL store cost (incl. zero-order nights)
CREATE OR REPLACE VIEW v_city_night_pnl AS
WITH o AS (
    SELECT city, COUNT(*) AS night_orders, SUM(gmv) AS gmv, SUM(net_revenue) AS net_revenue,
           SUM(rider_cost) AS rider_cost, SUM(packaging_cost) AS packaging_cost, SUM(variable_cm) AS variable_cm
    FROM v_orders WHERE is_post_launch AND is_night GROUP BY city
), s AS (SELECT city, SUM(store_cost) AS store_cost FROM v_store_nights GROUP BY city)
SELECT o.*, s.store_cost, o.variable_cm - s.store_cost AS cm,
       (o.variable_cm - s.store_cost) / o.night_orders AS cm_per_order
FROM o JOIN s USING (city);

-- Hourly P&L since launch (store cost charged to the hour of the orders that absorb it;
-- zero-order store-night cost is not hour-specific and is reported separately)
CREATE OR REPLACE VIEW v_hourly_pnl AS
SELECT hour_ist, period, COUNT(*) AS orders, SUM(gmv) AS gmv, AVG(gmv) AS aov,
       SUM(net_revenue) AS net_revenue, SUM(rider_cost) AS rider_cost, SUM(packaging_cost) AS packaging_cost,
       SUM(store_cost_alloc) AS store_cost_alloc, SUM(cm) AS cm, AVG(cm) AS cm_per_order
FROM v_orders WHERE is_post_launch GROUP BY 1, 2;

-- One row per ASSIGNED experiment user (42,000), outcomes since launch; zero-order users included
CREATE OR REPLACE VIEW v_experiment_users AS
SELECT a.customer_id, a.experiment_group, c.city, c.signup_date,
       COUNT(o.order_id) FILTER (WHERE o.is_post_launch AND o.is_night)      AS night_orders,
       COUNT(o.order_id) FILTER (WHERE o.is_post_launch AND NOT o.is_night)  AS day_orders,
       COUNT(o.order_id) FILTER (WHERE o.is_post_launch)                     AS post_orders,
       COUNT(o.order_id) FILTER (WHERE NOT o.is_post_launch)                 AS pre_orders,
       COALESCE(SUM(o.gmv) FILTER (WHERE o.is_post_launch AND o.is_night), 0) AS night_gmv,
       COALESCE(SUM(o.net_revenue) FILTER (WHERE o.is_post_launch), 0)      AS post_net_revenue,
       COALESCE(SUM(o.variable_cm) FILTER (WHERE o.is_post_launch), 0)      AS post_variable_cm,
       COALESCE(SUM(o.variable_cm) FILTER (WHERE o.is_post_launch AND o.is_night), 0) AS night_variable_cm
FROM experiment_assignment a
JOIN customers c USING (customer_id)
LEFT JOIN v_orders o USING (customer_id)
GROUP BY 1, 2, 3, 4;

-- Metric dictionary for the AI assistant
CREATE OR REPLACE VIEW v_metric_definitions AS
SELECT * FROM (VALUES
  ('night', 'Order placed 00:00:00-03:59:59 IST (is_night = TRUE)'),
  ('since_launch', 'order_ts_ist >= 2026-09-28 00:00 IST (is_post_launch = TRUE)'),
  ('gmv', 'Basket value in INR before discount'),
  ('net_gmv', 'GMV minus refunded amount (refund linked to the parent order)'),
  ('net_revenue', '22% x (GMV - discount) + delivery fee'),
  ('variable_cm', 'net_revenue - rider cost (by IST hour) - INR 7 packaging'),
  ('cm', 'variable_cm - allocated night store cost (INR 2,300 per night-enabled store-night / its orders)'),
  ('cm_per_night_order_full', 'Use v_city_night_pnl: includes cost of store-nights with zero orders'),
  ('on_time', 'delivered_minutes <= promised_minutes'),
  ('night_repeat_rate', 'Of customers with >=1 night order since launch, share with >=2 night orders'),
  ('refund_rate', 'SUM(refund_amount) / SUM(gmv)'),
  ('experiment_population', 'All 42,000 assigned users in v_experiment_users (zero-order users included)')
) AS t(metric, definition);
