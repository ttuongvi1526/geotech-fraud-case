-- Devices used by more than one customer (SQLite).
-- Rows whose value failed validation (dq_errors) are excluded.
-- Device ids are trimmed and upper-cased so formatting differences don't hide a match.
SELECT
    UPPER(TRIM(device_id))                  AS device_id,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    COUNT(*)                                AS n_transactions,
    GROUP_CONCAT(transaction_id)            AS transaction_ids,
    MIN(time_gmt7)                          AS first_seen_gmt7,
    MAX(time_gmt7)                          AS last_seen_gmt7
FROM transactions
WHERE transaction_id NOT IN (SELECT transaction_id FROM dq_errors WHERE field = 'device_id')
GROUP BY UPPER(TRIM(device_id))
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC, n_transactions DESC;
