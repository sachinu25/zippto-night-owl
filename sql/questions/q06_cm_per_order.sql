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
