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
