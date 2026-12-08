"""Validator for LLM-generated SQL (path B). Fail closed: anything not allowlisted is refused.

The validated tree is rewritten so each table is read through a sub-select that
  * exposes only the allowlisted columns of that table,
  * carries the configured provenance and the requester's account grant,
  * is bounded by the literal usage_date period found in the query.
Authorisation, the column allowlist and the period therefore never depend on the prompt
or on what the model chose to write.
"""

from dataclasses import dataclass
from datetime import date

import sqlglot
from sqlglot import exp

MAX_LIMIT = 500
MAX_PERIOD_DAYS = 366
MAX_TABLES = 3
# Output columns that say whose data a row is: an alias may not relabel them.
IDENTITY_COLUMNS = {"account_id", "data_source", "adapter", "role", "currency", "cost_basis"}
COST_COLUMNS = {"usage_date", "data_source", "adapter", "role", "currency", "cost_basis",
                "cost_amount", "observed_count", "missing_count", "last_ingested_at",
                "record_count", "observation_status", "year", "month"}  # fmt: skip
TABLES = {
    "daily_cost_by_service": COST_COLUMNS | {"account_id", "region", "service_name"},
    "daily_cost_by_account": COST_COLUMNS | {"account_id", "region"},
    "daily_cost_by_team": COST_COLUMNS | {"account_id", "region", "team"},
    "v_daily_billed": COST_COLUMNS - {"record_count", "observation_status", "year", "month"},
    "v_daily_service_costs": {"usage_date", "data_source", "adapter", "role", "currency",
                              "cost_basis", "service_name", "cost_amount", "missing_count"},
}  # fmt: skip
FUNCTIONS = (exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Count, exp.Round, exp.Coalesce, exp.Abs,
             exp.Cast, exp.TryCast, exp.DateTrunc, exp.TimestampTrunc, exp.Extract, exp.Year,
             exp.Month, exp.Day, exp.DayOfWeek, exp.Lower, exp.Upper, exp.If, exp.Case,
             exp.Nullif, exp.CurrentDate, exp.DateAdd, exp.DateSub, exp.DateDiff, exp.TsOrDsToDate,
             exp.Date, exp.Floor, exp.Ceil, exp.StrToDate, exp.DateStrToDate)  # fmt: skip
# Boolean connectors are modelled as functions by the parser; they are plain operators.
OPERATORS = (exp.And, exp.Or, exp.Xor)
FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command,
             exp.Copy, exp.Merge, exp.TruncateTable, exp.Into, exp.Set, exp.Use, exp.Pragma,
             exp.Attach, exp.Detach, exp.Grant, exp.Transaction, exp.Commit, exp.Describe,
             exp.Show, exp.LoadData, exp.Export, exp.Union, exp.Intersect, exp.Except, exp.With,
             exp.Lateral, exp.Unnest, exp.TableSample, exp.Parameter, exp.Placeholder,
             exp.SessionParameter, exp.UserDefinedFunction, exp.Lock, exp.Window)  # fmt: skip


class QueryRejected(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class GuardContext:
    data_source: str
    adapter: str
    roles: tuple[str, ...]
    currency: str
    cost_basis: str
    accounts: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidatedQuery:
    sql: str
    tables: tuple[str, ...]
    limit: int


def _string(value: str) -> exp.Expression:
    return exp.Literal.string(value)


def _literal_date(node) -> date | None:
    """DATE '2025-01-01', CAST('2025-01-01' AS DATE), date('2025-01-01') or a bare string."""
    if isinstance(node, exp.Cast) and not node.to.is_type("date"):
        return None
    if isinstance(node, (exp.Cast, exp.Date, exp.TsOrDsToDate, exp.DateStrToDate)):
        node = node.this
    if not isinstance(node, exp.Literal) or not node.is_string:
        return None
    try:
        return date.fromisoformat(node.this)
    except ValueError:
        return None


def _is_usage_date(node) -> bool:
    return isinstance(node, exp.Column) and node.name.lower() == "usage_date"


def _period(select: exp.Select) -> tuple[date, date]:
    """Literal period of one SELECT, read from the top-level AND terms of its WHERE only.

    A term below an OR, a comparison with another column or a non-literal value does not
    count: `usage_date = usage_date OR 1 = 1` gives no period and is refused.
    """
    where = select.args.get("where")
    lows, highs = [], []
    terms = list(where.this.flatten()) if where and isinstance(where.this, exp.And) else (
        [where.this] if where else [])  # fmt: skip
    for term in terms:
        term = term.unnest()
        if isinstance(term, exp.Between) and _is_usage_date(term.this):
            low, high = _literal_date(term.args["low"]), _literal_date(term.args["high"])
            if low and high:
                lows.append(low)
                highs.append(high)
            continue
        if not isinstance(term, (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ)):
            continue
        column_left = _is_usage_date(term.this)
        value = _literal_date(term.expression if column_left else term.this)
        if value is None or not (column_left or _is_usage_date(term.expression)):
            continue
        lower = isinstance(term, (exp.GT, exp.GTE)) == column_left
        if isinstance(term, exp.EQ):
            lows.append(value)
            highs.append(value)
        elif lower:
            lows.append(value)
        else:
            highs.append(value)
    if not lows or not highs:
        raise QueryRejected("period_required:literal_usage_date_bounds")
    start, end = max(lows), min(highs)
    if start > end or (end - start).days > MAX_PERIOD_DAYS:
        raise QueryRejected("period_out_of_range")
    return start, end


def _filter(table: str, context: GuardContext, period: tuple[date, date]) -> exp.Expression:
    conditions = [
        exp.column("usage_date").between(
            exp.cast(_string(period[0].isoformat()), "date"),
            exp.cast(_string(period[1].isoformat()), "date"),
        ),
        exp.column("data_source").eq(_string(context.data_source)),
        exp.column("adapter").eq(_string(context.adapter)),
        exp.column("currency").eq(_string(context.currency)),
        exp.column("cost_basis").eq(_string(context.cost_basis)),
        exp.column("role").isin(*[_string(role) for role in context.roles]),
    ]
    if context.accounts:
        conditions.append(exp.column("account_id").isin(*[_string(a) for a in context.accounts]))
    columns = [exp.column(name) for name in sorted(TABLES[table])]
    return exp.select(*columns).from_(exp.to_table(table)).where(exp.and_(*conditions))


def validate(sql: str, context: GuardContext, dialect: str = "duckdb") -> ValidatedQuery:
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 4000:
        raise QueryRejected("empty_or_oversized_sql")
    try:
        statements = sqlglot.parse(sql, read="athena")
    except sqlglot.errors.SqlglotError as exc:
        raise QueryRejected("unparseable_sql") from exc
    statements = [statement for statement in statements if statement is not None]
    if len(statements) != 1:
        raise QueryRejected("single_statement_required")
    tree = statements[0]
    if not isinstance(tree, exp.Select):
        raise QueryRejected("select_only")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN):
            raise QueryRejected(f"forbidden_construct:{type(node).__name__.lower()}")
        if isinstance(node, exp.Func) and (
            isinstance(node, exp.Anonymous) or not isinstance(node, (*FUNCTIONS, *OPERATORS))
        ):
            raise QueryRejected(f"function_not_allowed:{type(node).__name__.lower()}")
    tables = []
    for table in tree.find_all(exp.Table):
        if (
            table.args.get("db")
            or table.args.get("catalog")
            or not isinstance(table.this, exp.Identifier)
        ):
            raise QueryRejected("cross_schema_or_external_reference")
        name = table.name.lower()
        if name not in TABLES:
            raise QueryRejected(f"table_not_allowed:{name[:40]}")
        if context.accounts and "account_id" not in TABLES[name]:
            raise QueryRejected("unauthorized:table_without_account_dimension")
        tables.append(name)
    if not tables:
        raise QueryRejected("no_table")
    if len(tables) > MAX_TABLES:
        raise QueryRejected("too_many_tables")
    for join in tree.find_all(exp.Join):
        condition = join.args.get("on")
        keyed = condition is not None and any(
            isinstance(eq.this, exp.Column) and isinstance(eq.expression, exp.Column)
            for eq in condition.find_all(exp.EQ)
        )
        if not keyed and not join.args.get("using"):
            raise QueryRejected("join_condition_required")
    allowed = set().union(*(TABLES[name] for name in tables))
    aliases = {alias.alias.lower() for alias in tree.find_all(exp.Alias)}
    for alias in tree.find_all(exp.Alias):
        same = isinstance(alias.this, exp.Column) and alias.this.name.lower() == alias.alias.lower()
        if alias.alias.lower() in IDENTITY_COLUMNS and not same:
            raise QueryRejected(f"alias_not_allowed:{alias.alias[:40]}")
    for column in tree.find_all(exp.Column):
        # An alias is only a name for sorting, grouping or reading a derived table. The
        # scoped sub-selects below expose allowlisted columns only, so a name that is
        # neither cannot resolve to stored data.
        if column.name.lower() not in allowed | aliases:
            raise QueryRejected(f"column_not_allowed:{column.name[:40]}")
    limit = tree.args.get("limit")
    if limit is None:
        tree = tree.limit(MAX_LIMIT)
        size = MAX_LIMIT
    else:
        try:
            size = int(limit.expression.this)
        except (AttributeError, TypeError, ValueError) as exc:
            raise QueryRejected("literal_limit_required") from exc
        if size < 1 or size > MAX_LIMIT:
            raise QueryRejected("limit_out_of_range")
    if tree.args.get("offset") is not None:
        raise QueryRejected("offset_not_allowed")

    # Each table takes the literal period of the SELECT that reads it (refused if absent).
    for table in list(tree.find_all(exp.Table)):
        period = _period(table.find_ancestor(exp.Select))
        scoped = exp.Subquery(
            this=_filter(table.name.lower(), context, period),
            alias=exp.TableAlias(this=exp.to_identifier(table.alias or table.name)),
        )
        table.replace(scoped)
    return ValidatedQuery(tree.sql(dialect=dialect), tuple(sorted(set(tables))), size)
