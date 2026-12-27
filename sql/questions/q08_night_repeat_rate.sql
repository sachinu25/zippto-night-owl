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
