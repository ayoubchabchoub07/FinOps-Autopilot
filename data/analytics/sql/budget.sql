SELECT budget_amount
FROM finops_budgets
WHERE data_source = ? AND adapter = ? AND role = ? AND currency = ? AND cost_basis = ?
  AND scope_type = ? AND scope_id = ? AND period_month = ? AND effective_at <= ?
ORDER BY effective_at DESC
LIMIT 1
