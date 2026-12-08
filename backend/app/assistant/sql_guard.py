"""Validator for LLM-generated SQL (path B). Fail closed: anything not allowlisted is refused.

The validated tree is rewritten so each table is read through a filter carrying the
configured provenance and the requester's account grant. Authorisation therefore never
depends on the prompt or on what the model chose to write.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

MAX_LIMIT = 500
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


def _filter(table: str, context: GuardContext) -> exp.Expression:
    conditions = [
        exp.column("data_source").eq(_string(context.data_source)),
        exp.column("adapter").eq(_string(context.adapter)),
        exp.column("currency").eq(_string(context.currency)),
        exp.column("cost_basis").eq(_string(context.cost_basis)),
        exp.column("role").isin(*[_string(role) for role in context.roles]),
    ]
    if context.accounts:
        conditions.append(exp.column("account_id").isin(*[_string(a) for a in context.accounts]))
    return exp.select("*").from_(exp.to_table(table)).where(exp.and_(*conditions))


def validate(sql: str, context: GuardContext) -> ValidatedQuery:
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
    allowed = set().union(*(TABLES[name] for name in tables))
    aliases = {alias.alias.lower() for alias in tree.find_all(exp.Alias)}
    for column in tree.find_all(exp.Column):
        if column.name.lower() not in allowed | aliases:
            raise QueryRejected(f"column_not_allowed:{column.name[:40]}")
    for select in tree.find_all(exp.Select):
        where = select.args.get("where")
        if where is None or not any(
            c.name.lower() == "usage_date" for c in where.find_all(exp.Column)
        ):
            raise QueryRejected("period_required:filter_on_usage_date")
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

    def scope_table(node):
        if isinstance(node, exp.Table):
            alias = node.alias or node.name
            return exp.Subquery(this=_filter(node.name.lower(), context),
                                alias=exp.TableAlias(this=exp.to_identifier(alias)))  # fmt: skip
        return node

    rewritten = tree.transform(scope_table)
    return ValidatedQuery(rewritten.sql(dialect="duckdb"), tuple(sorted(set(tables))), size)
