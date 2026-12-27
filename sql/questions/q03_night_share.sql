-- Q3. Share of (delivered) orders since launch that are night orders
SELECT
    COUNT(*) FILTER (WHERE is_night)                         AS night_orders,
    COUNT(*)                                                 AS all_orders,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 2) AS night_share_pct
FROM sql_delivered
WHERE is_post_launch;
