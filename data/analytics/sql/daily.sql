SELECT usage_date, SUM(cost_amount) AS cost_amount,
       SUM(observed_count) AS observed_count, SUM(missing_count) AS missing_count
FROM {table}
WHERE {scope} AND usage_date BETWEEN ? AND ?
GROUP BY usage_date ORDER BY usage_date
