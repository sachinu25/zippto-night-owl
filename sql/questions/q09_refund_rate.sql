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
