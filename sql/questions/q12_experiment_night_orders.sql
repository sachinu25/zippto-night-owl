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
