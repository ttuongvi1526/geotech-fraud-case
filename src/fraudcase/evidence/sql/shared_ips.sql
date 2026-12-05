-- Exact IP addresses used by more than one customer (SQLite).
-- Rows whose value or key (transaction_id, customer) failed validation are excluded.
-- NOT EXISTS on row_no, not NOT IN on transaction_id: a NULL id must not empty the result.
SELECT
    TRIM(ip_address)                        AS ip_address,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    GROUP_CONCAT(transaction_id)            AS transaction_ids
FROM transactions t
WHERE NOT EXISTS (
    SELECT 1 FROM dq_errors e
    WHERE e.row_no = t.row_no AND e.field IN ('ip_address', 'transaction_id', 'customer')
)
GROUP BY TRIM(ip_address)
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC;
