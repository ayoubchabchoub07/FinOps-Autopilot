SELECT SUM(cost_amount) AS cost_amount,
       MAX(CASE WHEN observed_count > 0 THEN usage_date END) AS last_observed_date,
       SUM(observed_count) AS observed_count,
       SUM(missing_count) AS missing_count,
       MAX(last_ingested_at) AS last_ingested_at
FROM {table}
WHERE {scope} AND usage_date BETWEEN ? AND ?
