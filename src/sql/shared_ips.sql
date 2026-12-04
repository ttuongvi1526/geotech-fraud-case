-- Exact IP addresses used by more than one customer (SQLite).
-- Rows whose value failed validation (dq_errors) are excluded.
SELECT
    TRIM(ip_address)                        AS ip_address,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    GROUP_CONCAT(transaction_id)            AS transaction_ids
FROM transactions
WHERE transaction_id NOT IN (SELECT transaction_id FROM dq_errors WHERE field = 'ip_address')
GROUP BY TRIM(ip_address)
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC;
