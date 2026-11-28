SELECT service_name, SUM(cost_amount) AS cost_amount,
       SUM(missing_count) AS missing_count
FROM {table}
WHERE {scope} AND usage_date BETWEEN ? AND ?
GROUP BY service_name ORDER BY cost_amount DESC NULLS LAST, service_name
