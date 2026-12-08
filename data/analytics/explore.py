"""Cost exploration queries for the application layer (B07); same tables, same scope rules.

Identifiers come from fixed allowlists; every value is a bound parameter.
"""

from data.analytics.kpis import Scope, _query_scope, day

GROUPS = {
    "day": ["usage_date"],
    "service": ["service_name"],
    "account": ["account_id"],
    "day_service": ["usage_date", "service_name"],
}
MEASURES = """SUM(cost_amount) AS cost_amount, SUM(observed_count) AS observed_count,
       SUM(missing_count) AS missing_count, MAX(last_ingested_at) AS last_ingested_at"""


def cost_breakdown(conn, scope: Scope, start, end, group_by: str, service: str | None = None):
    """Billed cost grouped by an allowlisted dimension inside one comparable scope.

    Reads daily_cost_by_service only, so a service filter and an account restriction can be
    combined without ever adding two aggregate tables together.
    """
    if group_by not in GROUPS:
        raise ValueError("unsupported group_by")
    start, end = day(start), day(end)
    if start > end:
        raise ValueError("start date must precede end date")
    if scope.scope_type not in {"global", "service"}:
        raise ValueError("cost_breakdown supports global or service scope")
    _, clause, values = _query_scope(scope)
    if service is not None:
        clause += " AND service_name = ?"
        values.append(service)
    columns = ", ".join(GROUPS[group_by])
    order = "cost_amount DESC NULLS LAST, " + columns if "usage_date" not in columns else columns
    cursor = conn.execute(
        f"SELECT {columns}, {MEASURES} FROM daily_cost_by_service "
        f"WHERE {clause} AND usage_date BETWEEN ? AND ? GROUP BY {columns} ORDER BY {order}",
        [*values, start, end],
    )
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def dimensions(conn, scope: Scope) -> dict:
    """Distinct services/accounts and observed date range visible in this scope."""
    _, clause, values = _query_scope(scope)
    base = f"FROM daily_cost_by_service WHERE {clause}"
    services = [r[0] for r in conn.execute(
        f"SELECT DISTINCT service_name {base} ORDER BY 1", values).fetchall()]  # fmt: skip
    accounts = [r[0] for r in conn.execute(
        f"SELECT DISTINCT account_id {base} ORDER BY 1", values).fetchall()]  # fmt: skip
    first, last = conn.execute(
        f"SELECT MIN(usage_date), MAX(CASE WHEN observed_count > 0 THEN usage_date END) {base}",
        values,
    ).fetchone()
    return {"services": services, "accounts": accounts, "first_date": first,
            "last_observed_date": last}  # fmt: skip
