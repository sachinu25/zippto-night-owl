-- Q11. Raw rows whose timestamp is stamped in UTC (ISO-8601 with 'Z' suffix)
SELECT
    source_system,
    COUNT(*)                                          AS raw_rows,
    COUNT(*) FILTER (WHERE created_at LIKE '%Z')      AS utc_rows
FROM orders_raw
GROUP BY ROLLUP (source_system)
ORDER BY source_system NULLS LAST;
