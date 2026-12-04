-- Supporting query (not required by the brief): exact IP addresses used by more
-- than one customer. Weaker than a shared device - many people can sit behind one
-- VPN / NAT / mobile-carrier IP - but it is how Minh's case connects to Thao's.
SELECT
    TRIM(ip_address)                        AS ip_address,
    COUNT(DISTINCT customer)                AS n_customers,
    GROUP_CONCAT(DISTINCT customer)         AS customers,
    GROUP_CONCAT(transaction_id)            AS transaction_ids
FROM transactions
GROUP BY TRIM(ip_address)
HAVING COUNT(DISTINCT customer) > 1
ORDER BY n_customers DESC;
