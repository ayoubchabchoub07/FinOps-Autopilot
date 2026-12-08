"""Single business layer; explicit comparable scope and exact monetary arithmetic."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

from data.contracts import CATALOG, validate_record

SQL = Path(__file__).with_name("sql")
SCOPE_FIELDS = ("data_source", "adapter", "role", "currency", "cost_basis")


@dataclass(frozen=True)
class Scope:
    data_source: str
    adapter: str
    role: str
    currency: str
    cost_basis: str
    scope_type: str = "global"
    scope_id: str = "*"
    # B07: explicit timeline policy. `roles` lists the disjoint chronological splits read
    # together under the label `role`; `accounts` restricts a requester (authorisation).
    roles: tuple = ()
    accounts: tuple = ()

    def __post_init__(self):
        if any(not r or r == "*" for r in self.roles) or any(not a for a in self.accounts):
            raise ValueError("explicit roles and accounts required")
        if self.data_source not in {"synthetic", "public", "aws_real"}:
            raise ValueError("explicit data_source required")
        if self.currency != "USD" or self.cost_basis not in {"unblended", "amortized", "billed"}:
            raise ValueError("unsupported currency or billed cost basis")
        if not self.adapter or not self.role or self.adapter == "*" or self.role == "*":
            raise ValueError("explicit adapter and role required")
        if self.scope_type not in {"global", "account", "service", "team"} or not self.scope_id:
            raise ValueError("invalid scope")
        if self.scope_type == "global" and self.scope_id != "*":
            raise ValueError("global scope_id must be '*'")


def number(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, (float, bool)):
        raise ValueError("exact decimal required, not float or bool")
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("invalid decimal") from exc
    if not result.is_finite():
        raise ValueError("finite decimal required")
    return result


def day(value) -> date:
    return date.fromisoformat(value) if isinstance(value, str) else value


def _query_scope(scope: Scope):
    table, column = {
        "global": ("daily_cost_by_service", None),
        "account": ("daily_cost_by_account", "account_id"),
        "service": ("daily_cost_by_service", "service_name"),
        "team": ("daily_cost_by_team", "team"),
    }[scope.scope_type]
    clause = " AND ".join(f"{field} = ?" for field in SCOPE_FIELDS if field != "role")
    values = [getattr(scope, field) for field in SCOPE_FIELDS if field != "role"]
    for name, members in (("role", scope.roles or (scope.role,)), ("account_id", scope.accounts)):
        if members:
            clause += f" AND {name} IN ({','.join('?' * len(members))})"
            values += list(members)
    if column:
        clause += f" AND {column} = ?"
        values.append(scope.scope_id)
    return table, clause, values


def _rows(conn, template, scope, start, end):
    start, end = day(start), day(end)
    if start > end:
        raise ValueError("start date must precede end date")
    table, clause, values = _query_scope(scope)
    sql = (SQL / template).read_text(encoding="utf-8").format(table=table, scope=clause)
    cursor = conn.execute(sql, [*values, start, end])
    return [
        dict(zip([c[0] for c in cursor.description], row, strict=True)) for row in cursor.fetchall()
    ]


def spend(conn, scope: Scope, start, end) -> dict:
    """Observed billed sum only; null when nothing observed, explicit coverage."""
    return _rows(conn, "spend.sql", scope, start, end)[0]


def top_services(conn, scope: Scope, start, end) -> list[dict]:
    if scope.scope_type not in {"global", "service"}:
        raise ValueError("top_services currently supports global or service scope")
    return _rows(conn, "top_services.sql", scope, start, end)


def mtd(conn, scope: Scope, as_of) -> dict:
    as_of = day(as_of)
    start = as_of.replace(day=1)
    result = spend(conn, scope, start, as_of)
    daily = _rows(conn, "daily.sql", scope, start, as_of)
    present = {row["usage_date"] for row in daily}
    result["absent_dates"] = [
        start + timedelta(days=i)
        for i in range(as_of.day)
        if start + timedelta(days=i) not in present
    ]
    result["coverage_complete_through_as_of"] = (
        bool(daily) and not result["absent_dates"] and not result["missing_count"]
    )
    last = result["last_observed_date"]
    historical = [row for row in daily if last is not None and row["usage_date"] <= last]
    result["actuals_complete"] = (
        last is not None
        and not any(d <= last for d in result["absent_dates"])
        and not any(row["missing_count"] for row in historical)
    )
    result["as_of"] = as_of
    return result


def validate_budgets(rows: list[dict]) -> list[dict]:
    """B03 budget contract plus explicit comparable provenance and cost basis."""
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("budgets must be a list of objects")
    fields = CATALOG["datasets"]["finops_budgets"]["fields"]
    extra = {"data_source", "adapter", "role", "cost_basis"}
    seen = set()
    for row in rows:
        if set(row) != set(fields) | extra:
            raise ValueError("budget schema requires contract fields and explicit provenance/base")
        validate_record("finops_budgets", {key: row[key] for key in fields})
        scoped = Scope(**{key: row[key] for key in (*SCOPE_FIELDS, "scope_type", "scope_id")})
        effective = datetime.fromisoformat(row["effective_at"]).astimezone(UTC)
        key = (scoped, row["period_month"], effective)
        if key in seen:
            raise ValueError("ambiguous duplicate budget revision")
        seen.add(key)
        amount = number(row["budget_amount"])
        if amount.as_tuple().exponent < -12 or amount >= Decimal("1e26"):
            raise ValueError("budget exceeds decimal(38,12)")
    return rows


def budget_amount(rows, scope: Scope, as_of) -> Decimal | None:
    as_of = day(as_of)
    cutoff = datetime.combine(as_of, time.max, UTC)
    eligible = [
        row
        for row in validate_budgets(rows)
        if row["period_month"] == as_of.strftime("%Y-%m")
        and all(
            row[key] == getattr(scope, key) for key in (*SCOPE_FIELDS, "scope_type", "scope_id")
        )
        and datetime.fromisoformat(row["effective_at"]) <= cutoff
    ]
    if not eligible:
        return None
    return number(
        max(eligible, key=lambda row: datetime.fromisoformat(row["effective_at"]))["budget_amount"]
    )


def budget_for(conn, scope: Scope, as_of) -> Decimal | None:
    """Latest effective comparable budget from the typed CURATED catalogue."""
    as_of = day(as_of)
    values = [getattr(scope, field) for field in SCOPE_FIELDS]
    row = conn.execute(
        (SQL / "budget.sql").read_text(encoding="utf-8"),
        [
            *values,
            scope.scope_type,
            scope.scope_id,
            as_of.strftime("%Y-%m"),
            datetime.combine(as_of, time.max),
        ],
    ).fetchone()
    return row[0] if row else None


def forecast_eom(
    actual_mtd, last_observed_date, daily_forecast, *, budget=None, actuals_complete=True
) -> dict:
    """Already scoped daily series from ONE selected run; caller owns scope matching.

    No model or forecasts are generated here. Missing coverage produces N/A.
    """
    if last_observed_date is None or actual_mtd is None:
        return {"forecast_eom": None, "budget_variance": None}
    last = day(last_observed_date)
    end = last.replace(day=monthrange(last.year, last.month)[1])
    series = {}
    for row in daily_forecast:
        target = day(row["target_date"])
        if target in series:
            raise ValueError("duplicate forecast date: select one scoped daily series/run")
        series[target] = number(row["predicted_cost"])
    targets = [last + timedelta(days=i) for i in range(1, (end - last).days + 1)]
    total = None
    with localcontext() as context:
        context.prec = 50
        if (
            actual_mtd is not None
            and actuals_complete
            and all(series.get(d) is not None for d in targets)
        ):
            total = number(actual_mtd) + sum((series[d] for d in targets), Decimal(0))
        variance = total - number(budget) if total is not None and budget is not None else None
    return {"forecast_eom": total, "budget_variance": variance}


def anomaly_count(events) -> int:
    """Count distinct open event IDs in an already filtered snapshot."""
    return len({event["event_id"] for event in events if event["status"] == "open"})


def cpu_request_utilization(used, requested) -> Decimal | None:
    used, requested = number(used), number(requested)
    if used is None or requested is None or requested == 0:
        return None
    if used < 0 or requested < 0:
        raise ValueError("negative CPU metric")
    with localcontext() as context:
        context.prec = 38
        return used / requested


def potential_savings(current, proposed) -> Decimal | None:
    """Comparable monthly estimates, never a claim of realized savings."""
    current, proposed = number(current), number(proposed)
    with localcontext() as context:
        context.prec = 50
        return current - proposed if current is not None and proposed is not None else None
