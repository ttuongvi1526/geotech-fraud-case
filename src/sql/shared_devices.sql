-- Devices used by more than one customer.
-- Device ids are normalised (trim + upper) so 'a8:20:...' and 'A8:20:... ' count
-- as the same device. Dialect: SQLite (also runs unchanged on DuckDB).
SELECT
    UPPER(TRIM(device_id))                  AS device_id,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    COUNT(*)                                AS n_transactions,
    GROUP_CONCAT(transaction_id)            AS transaction_ids,
    MIN(time_gmt7)                          AS first_seen_gmt7,
    MAX(time_gmt7)                          AS last_seen_gmt7
FROM transactions
GROUP BY UPPER(TRIM(device_id))
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC, n_transactions DESC;
