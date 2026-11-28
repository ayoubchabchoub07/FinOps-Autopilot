CREATE VIEW v_daily_billed AS
SELECT usage_date, data_source, adapter, role, currency, cost_basis,
       SUM(cost_amount) AS cost_amount, SUM(observed_count) AS observed_count,
       SUM(missing_count) AS missing_count, MAX(last_ingested_at) AS last_ingested_at
FROM daily_cost_by_service
GROUP BY usage_date, data_source, adapter, role, currency, cost_basis;

CREATE VIEW v_daily_service_costs AS
SELECT usage_date, data_source, adapter, role, currency, cost_basis, service_name,
       SUM(cost_amount) AS cost_amount, SUM(missing_count) AS missing_count
FROM daily_cost_by_service
GROUP BY usage_date, data_source, adapter, role, currency, cost_basis, service_name;

CREATE VIEW v_k8s_allocation AS
SELECT * FROM daily_k8s_usage;
