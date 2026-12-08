"""The three assistant tools. Every result carries period, provenance and row limits."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.assistant.sql_guard import GuardContext, QueryRejected, validate
from backend.app.core.config import Principal
from backend.app.services import finops
from backend.app.services.store import DataUnavailable, QueryTimeout, Store
from data.analytics import kpis

ROW_LIMIT = 50
QUERY_TIMEOUT_SECONDS = 10


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TemplateParams(_Strict):
    start: date | None = None
    end: date | None = None
    service: str | None = Field(None, max_length=80)
    account: str | None = Field(None, max_length=80)
    limit: int = Field(5, ge=1, le=20)


class RunQueryInput(_Strict):
    """Path A: a named parametrised template. Path B: candidate SQL, validated before use."""

    template: Literal["total_spend", "top_services", "daily_trend", "spend_by_account",
                      "budget_status"] | None = None  # fmt: skip
    params: TemplateParams = TemplateParams()
    sql: str | None = Field(None, max_length=4000)


class GetForecastInput(_Strict):
    service: str | None = Field(None, max_length=80)
    account: str | None = Field(None, max_length=80)


class GetAnomaliesInput(_Strict):
    start: date | None = None
    end: date | None = None
    service: str | None = Field(None, max_length=80)
    account: str | None = Field(None, max_length=80)


INPUTS = {"run_athena_query": RunQueryInput, "get_forecast": GetForecastInput,
          "get_anomalies": GetAnomaliesInput}  # fmt: skip
DESCRIPTIONS = {
    "run_athena_query": "Read billed cost data. Prefer a template; otherwise one SELECT on the "
                        "allowlisted cost tables with a usage_date filter and a LIMIT.",
    "get_forecast": "30-day cost forecast of the selected run and end-of-month estimate.",
    "get_anomalies": "Detected spend anomalies with expected cost and deviation.",
}  # fmt: skip


def tool_specs() -> list[dict]:
    return [{"name": name, "description": DESCRIPTIONS[name],
             "input_schema": model.model_json_schema()} for name, model in INPUTS.items()]  # fmt: skip


def _result(tool, data=None, error=None, detail=None, period=None, store=None, **extra) -> dict:
    return {"tool": tool, "ok": error is None, "error": error, "detail": detail, "data": data,
            "period": period, "provenance": finops.provenance(store) if store else None, **extra}  # fmt: skip


def _period(store, params: TemplateParams):
    end = params.end or store.default_as_of()
    start = params.start or end.replace(day=1)
    if start > end:
        raise ValueError("start after end")
    return start, end


def _template(store: Store, who: Principal, request: RunQueryInput) -> dict:
    params, name = request.params, request.template
    start, end = _period(store, params)
    period = {"start": start.isoformat(), "end": end.isoformat()}
    if name == "budget_status":
        rows = finops.budgets(store, who, end)["rows"]
        month = end.strftime("%Y-%m")
        data = [row for row in rows if row["period_month"] == month]
        return _result("run_athena_query", data, period={"month": month}, store=store, path="A",
                       template=name, engine=store.engine, truncated=False)  # fmt: skip
    group = {"total_spend": "day", "top_services": "service", "daily_trend": "day",
             "spend_by_account": "account"}[name]  # fmt: skip
    answer = finops.costs(store, who, start, end, group, params.service, params.account,
                          page_size=1000)  # fmt: skip
    rows = answer["rows"]
    if name == "total_spend":
        data = answer["total"]
        empty = data["cost_amount"] is None
    else:
        limit = params.limit if name == "top_services" else ROW_LIMIT
        data, empty = rows[:limit], not rows
    if empty:
        return _result("run_athena_query", None, "insufficient_data", "no observed cost in period",
                       period, store, path="A", template=name)  # fmt: skip
    return _result("run_athena_query", data, period=period, store=store, path="A", template=name,
                   engine=store.engine, row_limit=ROW_LIMIT,
                   truncated=isinstance(data, list) and len(rows) > len(data))  # fmt: skip


def _generated(store: Store, who: Principal, sql: str) -> dict:
    settings = store.settings
    context = GuardContext(settings.data_source, settings.adapter, settings.roles,
                           settings.currency, settings.cost_basis, who.accounts)  # fmt: skip
    try:
        query = validate(sql, context, store.dialect)
    except QueryRejected as exc:
        return _result("run_athena_query", None, "query_rejected", exc.reason, store=store,
                       path="B")  # fmt: skip
    try:
        rows = store.query(query.sql, timeout=QUERY_TIMEOUT_SECONDS, dialect=store.dialect)
    except QueryTimeout:
        return _result("run_athena_query", None, "tool_failed", "query_timeout", store=store,
                       path="B", tables=query.tables)  # fmt: skip
    data = finops.plain(rows[:ROW_LIMIT])
    if not rows or all(value is None for row in rows for value in row.values()):
        return _result("run_athena_query", None, "insufficient_data", "query returned no value",
                       store=store, path="B", tables=query.tables)  # fmt: skip
    return _result("run_athena_query", data, period={"from": "usage_date filter in validated SQL"},
                   store=store, path="B", engine=store.engine, tables=query.tables,
                   row_limit=ROW_LIMIT, truncated=len(rows) > ROW_LIMIT)  # fmt: skip


def execute(store: Store, who: Principal, name: str, arguments: dict) -> dict:
    """Validate input, run one tool, and convert every failure into a safe error code."""
    if name not in INPUTS:
        return _result(name, None, "tool_failed", "unknown tool")
    try:
        request = INPUTS[name].model_validate(arguments)
    except ValidationError as exc:
        return _result(
            name, None, "tool_failed", f"invalid arguments: {exc.error_count()} error(s)"
        )
    try:
        if name == "run_athena_query":
            if (request.template is None) == (request.sql is None):
                return _result(name, None, "tool_failed", "exactly one of template or sql")
            if request.template:
                return _template(store, who, request)
            return _generated(store, who, request.sql)
        if name == "get_forecast":
            data = finops.forecast(store, who, request.service, request.account)
            if not data["forecast"]:
                return _result(name, None, "insufficient_data", "no forecast for this filter",
                               store=store)  # fmt: skip
            eom = data["end_of_month"]
            estimate = eom["forecast_eom_incomplete_actuals"] or {}
            compact = {
                "cutoff": data["cutoff"], "next_30_days_total": data["next_30_days_total"],
                "first_target": data["forecast"][0]["target_date"],
                "last_target": data["forecast"][-1]["target_date"],
                "month_to_date": eom["mtd"]["cost_amount"], "month_end": eom["month_end"],
                "forecast_end_of_month": eom["forecast_eom"] or estimate.get("forecast_eom"),
                "end_of_month_caveat": eom["reason"], "budget": eom["budget"],
                "budget_variance": eom["budget_variance"] or estimate.get("budget_variance"),
                "model": data["model"]["version"],
            }  # fmt: skip
            period = {"start": compact["first_target"], "end": compact["last_target"]}
            return _result(name, compact, period=period, store=store)
        data = finops.anomalies(store, who, request.start, request.end, request.service,
                                request.account, page_size=ROW_LIMIT)  # fmt: skip
        period = {"start": request.start.isoformat() if request.start else None,
                  "end": data["through"]}  # fmt: skip
        events = [{key: event[key] for key in ("usage_date", "account_id", "service_name",
                                               "actual_cost", "expected_cost", "deviation",
                                               "deviation_pct", "severity", "status")}
                  for event in data["rows"]]  # fmt: skip
        return _result(name, {"open_count": data["open_count"], "events": events}, period=period,
                       store=store, row_limit=ROW_LIMIT, truncated=data["row_count"] > ROW_LIMIT)  # fmt: skip
    except finops.Forbidden as exc:
        return _result(name, None, "unauthorized", str(exc))
    except DataUnavailable as exc:
        return _result(name, None, "insufficient_data", str(exc))
    except (ValueError, kpis.InvalidOperation) as exc:
        return _result(name, None, "tool_failed", str(exc)[:200])
    except Exception:  # noqa: BLE001 - a tool must never leak internals to the model or user
        return _result(name, None, "tool_failed", "internal error")
