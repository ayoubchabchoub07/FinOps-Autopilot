"""Application use cases. KPI formulas live in data.analytics.kpis, never re-derived here."""

from calendar import monthrange
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from backend.app.core.config import Principal
from backend.app.services.store import DataUnavailable, Store
from data.analytics import explore, kpis


class Forbidden(Exception):
    pass


def plain(value):
    """JSON-safe: exact decimals as strings, dates as ISO text."""
    if isinstance(value, Decimal):
        return (
            format(value.normalize(), "f") if value == value.to_integral() else format(value, "f")
        )
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def scoped(store: Store, who: Principal, service=None, account=None) -> kpis.Scope:
    """Comparable scope for a requester; an account outside their grant is refused."""
    if account and who.accounts and account not in who.accounts:
        raise Forbidden("account_not_authorized")
    scope = store.scope(who, "service" if service else "global", service or "*")
    return replace(scope, accounts=(account,)) if account else scope


def provenance(store: Store) -> dict:
    settings = store.settings
    label = "SYNTHETIC/DEMO" if settings.data_source == "synthetic" else settings.data_source
    info = {"data_source": settings.data_source, "adapter": settings.adapter, "label": label,
            "currency": settings.currency, "cost_basis": settings.cost_basis,
            "curated_run_id": settings.curated_run_id, "roles_read_as_timeline": settings.roles,
            "ml_run_id": None, "model_version": None, "forecast_generated_at": None}  # fmt: skip
    try:
        summary = store.ml()["summary"]
        info.update(ml_run_id=summary["run_id"], model_version=summary["forecast"]["model_version"],
                    forecast_generated_at=summary["generated_at"],
                    forecast_cutoff=summary["identity"]["cutoff"])  # fmt: skip
    except DataUnavailable as exc:
        info["ml_unavailable"] = str(exc)
    return plain(info)


def _forecast_rows(store, who, service=None, account=None) -> list[dict]:
    """Daily sum of the selected run's predictions over the series the requester may see."""
    rows = [
        row for row in store.ml()["forecast"]
        if (not who.accounts or row["account_id"] in who.accounts)
        and (account is None or row["account_id"] == account)
        and (service is None or row["service_name"] == service)
    ]  # fmt: skip
    daily = {}
    for row in rows:
        entry = daily.setdefault(row["target_date"], {"predicted_cost": Decimal(0), "lower": Decimal(0),
                                                      "upper": Decimal(0), "bounds": True, "series": 0})  # fmt: skip
        entry["predicted_cost"] += Decimal(row["predicted_cost"])
        entry["series"] += 1
        if row["prediction_lower"] is None:
            entry["bounds"] = False
        else:
            entry["lower"] += Decimal(row["prediction_lower"])
            entry["upper"] += Decimal(row["prediction_upper"])
    return [
        {"target_date": target, "predicted_cost": e["predicted_cost"], "series_count": e["series"],
         # Summed per-series bands are a conservative envelope, not a calibrated interval.
         "prediction_lower": e["lower"] if e["bounds"] else None,
         "prediction_upper": e["upper"] if e["bounds"] else None}
        for target, e in sorted(daily.items())
    ]  # fmt: skip


def end_of_month(store, who, as_of: date, service=None, account=None) -> dict:
    """MTD + forecast of the remaining days of the same month (not the next-30-days sum)."""
    scope = scoped(store, who, service, account)
    month = store.with_connection(lambda conn: kpis.mtd(conn, scope, as_of))
    result = {"mtd": month, "forecast_eom": None, "forecast_eom_incomplete_actuals": None,
              "budget": None, "budget_variance": None, "reason": None}  # fmt: skip
    comparable = scope.scope_type == "global" and not scope.accounts
    if comparable:
        result["budget"] = store.with_connection(lambda conn: kpis.budget_for(conn, scope, as_of))
    try:
        cutoff = store.forecast_cutoff()
        daily = _forecast_rows(store, who, service, account)
    except DataUnavailable as exc:
        result["reason"] = str(exc)
        return result
    last = month["last_observed_date"]
    if last is None:
        result["reason"] = "no_observed_cost_in_month"
    elif last != cutoff or as_of != cutoff:
        result["reason"] = "forecast_run_cutoff_differs_from_as_of"
    else:
        strict = kpis.forecast_eom(month["cost_amount"], last, daily, budget=result["budget"],
                                   actuals_complete=month["actuals_complete"])  # fmt: skip
        result["forecast_eom"] = strict["forecast_eom"]
        result["budget_variance"] = strict["budget_variance"]
        if strict["forecast_eom"] is None:
            # Contract: a historical hole blocks the KPI. The observed-only figure is exposed
            # separately and labelled, never substituted for the KPI.
            partial = kpis.forecast_eom(month["cost_amount"], last, daily, budget=result["budget"])
            result["forecast_eom_incomplete_actuals"] = partial
            result["reason"] = "actuals_incomplete_missing_observations"
    return result


def overview(store: Store, who: Principal, as_of: date | None) -> dict:
    as_of = as_of or store.default_as_of()
    scope = scoped(store, who)
    eom = end_of_month(store, who, as_of)
    start = as_of.replace(day=1)
    top = store.with_connection(lambda conn: kpis.top_services(conn, scope, start, as_of))
    data = {"as_of": as_of, "mtd": eom["mtd"], "forecast_eom": eom["forecast_eom"],
            "forecast_eom_incomplete_actuals": eom["forecast_eom_incomplete_actuals"],
            "forecast_reason": eom["reason"], "budget": eom["budget"],
            "budget_variance": eom["budget_variance"], "top_services": top[:5],
            "open_anomalies": None, "next_30_days_forecast": None}  # fmt: skip
    try:
        events = _visible_events(store, who, None, as_of)
        data["open_anomalies"] = kpis.anomaly_count(events)
        daily = _forecast_rows(store, who)
        data["next_30_days_forecast"] = {
            "total": sum((row["predicted_cost"] for row in daily), Decimal(0)),
            "days": len(daily),
            "first_target": daily[0]["target_date"] if daily else None,
            "last_target": daily[-1]["target_date"] if daily else None,
        }
    except DataUnavailable:
        pass
    return plain(data)


def costs(store, who, start: date, end: date, group_by="day", service=None, account=None,
          page=1, page_size=100) -> dict:  # fmt: skip
    scope = scoped(store, who, None, account)
    rows = store.with_connection(
        lambda conn: explore.cost_breakdown(conn, scope, start, end, group_by, service)
    )
    total = store.with_connection(
        lambda conn: kpis.spend(conn, scoped(store, who, service, account), start, end)
    )
    offset = (page - 1) * page_size
    return plain({"total": total, "group_by": group_by, "rows": rows[offset:offset + page_size],
                  "page": page, "page_size": page_size, "row_count": len(rows)})  # fmt: skip


def forecast(store, who, service=None, account=None) -> dict:
    scope = scoped(store, who, None, account)
    cutoff = store.forecast_cutoff()
    daily = _forecast_rows(store, who, service, account)
    history = store.with_connection(
        lambda conn: explore.cost_breakdown(
            conn, scope, cutoff - timedelta(days=59), cutoff, "day", service
        )  # fmt: skip
    )
    summary = store.ml()["summary"]
    eom = end_of_month(store, who, cutoff, service, account)
    month_end = cutoff.replace(day=monthrange(cutoff.year, cutoff.month)[1])
    return plain({
        "cutoff": cutoff, "history": history, "forecast": daily,
        "next_30_days_total": sum((r["predicted_cost"] for r in daily), Decimal(0)),
        "end_of_month": {**eom, "month_end": month_end},
        "model": {"selected": summary["selection"]["selected_model"],
                  "version": summary["forecast"]["model_version"],
                  "best_baseline": summary["selection"]["best_baseline"],
                  "advanced_model_beats_baseline": summary["selection"]["advanced_model_beats_baseline"],
                  "test_metrics": summary["test_global"],
                  "interval_coverage": summary["interval_coverage"],
                  "external_validation": summary["external_validation"]},
    })  # fmt: skip


def _visible_events(store, who, start: date | None, end: date | None, service=None, account=None,
                    status=None) -> list[dict]:  # fmt: skip
    if account and who.accounts and account not in who.accounts:
        raise Forbidden("account_not_authorized")
    return [
        event for event in store.ml()["anomalies"]
        if (not who.accounts or event["account_id"] in who.accounts)
        and (account is None or event["account_id"] == account)
        and (service is None or event["service_name"] == service)
        and (status is None or event["status"] == status)
        and (start is None or event["usage_date"] >= start.isoformat())
        and (end is None or event["usage_date"] <= end.isoformat())
    ]  # fmt: skip


def anomalies(store, who, start=None, end=None, service=None, account=None, status=None,
              page=1, page_size=50) -> dict:  # fmt: skip
    end = end or store.default_as_of()
    events = _visible_events(store, who, start, end, service, account, status)
    events.sort(key=lambda event: (event["usage_date"], event["event_id"]), reverse=True)
    offset = (page - 1) * page_size
    detectors = store.ml()["summary"]["anomalies"]["detectors"]
    return plain({"open_count": kpis.anomaly_count(events), "row_count": len(events),
                  "rows": events[offset:offset + page_size], "page": page, "page_size": page_size,
                  "evaluation": detectors, "through": end,
                  "limit": "Synthetic injected labels do not validate real incidents."})  # fmt: skip


def budgets(store, who, as_of: date | None) -> dict:
    as_of = as_of or store.default_as_of()
    scope = scoped(store, who)
    comparable = not scope.accounts
    first = store.with_connection(lambda conn: explore.dimensions(conn, scope))["first_date"]
    rows, cursor = [], first.replace(day=1) if first else None
    while cursor and cursor <= as_of:
        last_day = cursor.replace(day=monthrange(cursor.year, cursor.month)[1])
        end = min(last_day, as_of)
        actual = store.with_connection(lambda conn, s=cursor, e=end: kpis.spend(conn, scope, s, e))
        budget = (store.with_connection(lambda conn, e=end: kpis.budget_for(conn, scope, e))
                  if comparable else None)  # fmt: skip
        row = {"period_month": cursor.strftime("%Y-%m"), "actual_cost": actual["cost_amount"],
               "missing_count": actual["missing_count"], "budget_amount": budget,
               "month_complete": end == last_day, "actual_minus_budget": None,
               "forecast_eom": None, "forecast_budget_variance": None}  # fmt: skip
        if budget is not None and actual["cost_amount"] is not None and end == last_day:
            row["actual_minus_budget"] = actual["cost_amount"] - budget
        if end != last_day:
            eom = end_of_month(store, who, as_of)
            estimate = eom["forecast_eom_incomplete_actuals"] or {}
            row["forecast_eom"] = eom["forecast_eom"] or estimate.get("forecast_eom")
            row["forecast_budget_variance"] = (eom["budget_variance"]
                                               or estimate.get("budget_variance"))  # fmt: skip
            row["forecast_reason"] = eom["reason"]
        rows.append(row)
        cursor = last_day + timedelta(days=1)
    return plain({"as_of": as_of, "rows": rows,
                  "budget_source": "CURATED finops_budgets from a versioned config file",
                  "comparable_scope": comparable})  # fmt: skip


def resources(store, who) -> dict:
    accounts = who.accounts
    clause = f" WHERE account_id IN ({','.join('?' * len(accounts))})" if accounts else ""
    inventory = store.query(
        "SELECT snapshot_date, snapshot_at, account_id, region, resource_type, resource_id, state,"
        " attachment_state, cloudformation_stack_id, data_source, adapter"
        f" FROM resource_inventory_snapshot{clause} ORDER BY snapshot_date DESC, resource_id",
        accounts,
    )
    # Kubernetes allocation is an estimate with its own provenance; never added to the bill.
    k8s = [] if accounts else store.query(
        "SELECT usage_date, cluster_id, namespace, workload, container, allocated_cost_amount,"
        " currency, cost_basis, cpu_request_cores_mean, cpu_usage_cores_mean,"
        " cpu_request_utilization, data_source, adapter FROM daily_k8s_usage ORDER BY usage_date"
    )  # fmt: skip
    visible = [
        item for item in store.recommendations()
        if not accounts or item.get("account_id") in accounts
    ]  # fmt: skip
    # One comparable total: billed-basis estimates that are not blocked. Blocked items
    # (production, unknown environment) and Kubernetes allocation estimates are excluded,
    # so two cost bases are never added together.
    savings = [Decimal(item["expected_monthly_savings"]) for item in visible
               if item.get("expected_monthly_savings") is not None
               and item["proposal_status"] != "blocked"
               and not item["finding_type"].startswith("k8s_")]  # fmt: skip
    return plain({"inventory": inventory, "k8s_usage": k8s, "recommendations": visible,
                  "potential_monthly_savings_estimate": sum(savings, Decimal(0)) if savings else None,
                  "savings_note": "Estimate (current - proposed) for non-blocked billed-basis "
                                  "findings; Kubernetes allocation estimates are listed, not "
                                  "summed. Not a realised saving."})  # fmt: skip


def meta(store, who) -> dict:
    scope = scoped(store, who)
    dims = store.with_connection(lambda conn: explore.dimensions(conn, scope))
    return plain({**dims, "as_of": store.default_as_of(), "user": who.user,
                  "restricted_to_accounts": list(who.accounts)})  # fmt: skip
