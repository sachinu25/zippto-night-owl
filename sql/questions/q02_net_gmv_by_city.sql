-- Q2. Net GMV (GMV - refunds) by city since launch, ranked.
-- Refunds are attributed to the PARENT order (its IST time and city).
SELECT
    city,
    ROUND(SUM(gmv), 2)                      AS gmv,
    ROUND(SUM(refund_amount), 2)            AS refunds,
    ROUND(SUM(gmv) - SUM(refund_amount), 2) AS net_gmv,
    RANK() OVER (ORDER BY SUM(gmv) - SUM(refund_amount) DESC) AS rank
FROM sql_delivered
WHERE is_post_launch
GROUP BY city
ORDER BY net_gmv DESC;
