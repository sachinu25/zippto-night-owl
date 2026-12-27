-- Q4. Average order value (GMV) of night vs day orders since launch
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*)                                       AS orders,
    ROUND(AVG(gmv), 2)                             AS aov_gmv
FROM sql_delivered
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;
