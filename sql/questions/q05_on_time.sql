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
