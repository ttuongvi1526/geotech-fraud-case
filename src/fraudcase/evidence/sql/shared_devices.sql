-- Devices used by more than one customer (SQLite).
-- Rows whose value or key (transaction_id, customer) failed validation are excluded.
-- NOT EXISTS on row_no, not NOT IN on transaction_id: a NULL id must not empty the result.
-- Device ids are trimmed and upper-cased so formatting differences don't hide a match.
SELECT
    UPPER(TRIM(device_id))                  AS device_id,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    COUNT(*)                                AS n_transactions,
    GROUP_CONCAT(transaction_id)            AS transaction_ids,
    MIN(time_gmt7)                          AS first_seen_gmt7,
    MAX(time_gmt7)                          AS last_seen_gmt7
FROM transactions t
WHERE NOT EXISTS (
    SELECT 1 FROM dq_errors e
    WHERE e.row_no = t.row_no AND e.field IN ('device_id', 'transaction_id', 'customer')
)
GROUP BY UPPER(TRIM(device_id))
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC, n_transactions DESC;
