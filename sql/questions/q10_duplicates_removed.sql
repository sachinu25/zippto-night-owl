-- Q10. Duplicate order rows removed (same order_id, raw file)
SELECT
    COUNT(*)                                                 AS raw_rows,
    COUNT(DISTINCT order_id)                                 AS distinct_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id)                      AS duplicate_rows_removed,
    COUNT(*) FILTER (WHERE status <> 'REFUNDED')
      - COUNT(DISTINCT order_id) FILTER (WHERE status <> 'REFUNDED') AS duplicate_order_rows,
    COUNT(*) FILTER (WHERE status = 'REFUNDED')
      - COUNT(DISTINCT order_id) FILTER (WHERE status = 'REFUNDED')  AS duplicate_refund_rows,
    (SELECT COUNT(*) FROM (SELECT * EXCLUDE (raw_row_id) FROM orders_raw)) -
    (SELECT COUNT(*) FROM (SELECT DISTINCT * EXCLUDE (raw_row_id) FROM orders_raw)) AS byte_identical_duplicates
FROM orders_raw;
