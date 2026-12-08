"""Deterministic hand-computable fixtures: a sealed CURATED snapshot and a sealed ML run.

Built with DuckDB only (no Spark), using the same report/integrity format the catalogue
verifies. All amounts are artificial test values.

Costs: acct-a/EC2 = 10 per day, acct-a/S3 = 2 per day, acct-b/EC2 = 5 per day,
from 2025-11-01 to 2025-12-10. November is role `train`, December role `test`.
acct-a/S3 has a MISSING amount on 2025-12-05.
  November total            = 30 * 17            = 510
  December MTD (to the 10th) = 10*10 + 9*2 + 10*5 = 168, one missing observation
Forecast run (cutoff 2025-12-10): 10, 2 and 5 per day for 30 days -> 17 per day.
  Remaining December days = 21 -> 357 ; end of month = 168 + 357 = 525
Budget December (global) = 500 -> variance = +25.
"""

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import duckdb

from data.adapters.base import digest, json_bytes
from data.analytics.snapshots import inventory

SERIES = [("acct-a", "EC2", "10"), ("acct-a", "S3", "2"), ("acct-b", "EC2", "5")]
START, CUTOFF = date(2025, 11, 1), date(2025, 12, 10)
MISSING = ("acct-a", "S3", date(2025, 12, 5))
VIEWS = Path(__file__).resolve().parents[2] / "data/analytics/sql/views.sql"
COST = """usage_date DATE, data_source VARCHAR, adapter VARCHAR, role VARCHAR, currency VARCHAR,
cost_basis VARCHAR, account_id VARCHAR, region VARCHAR, {extra} cost_amount DECIMAL(38,12),
record_count BIGINT, observed_count BIGINT, missing_count BIGINT, last_ingested_at TIMESTAMPTZ,
observation_status VARCHAR, year INTEGER, month INTEGER"""
SCHEMAS = {
    "daily_cost_by_service": COST.format(extra="service_name VARCHAR,"),
    "daily_cost_by_account": COST.format(extra=""),
    "daily_cost_by_team": COST.format(extra="team VARCHAR,"),
    "daily_k8s_usage": """usage_date DATE, cluster_id VARCHAR, namespace VARCHAR, workload VARCHAR,
        container VARCHAR, allocated_cost_amount DECIMAL(38,12), currency VARCHAR,
        cost_basis VARCHAR, cpu_request_cores_mean DECIMAL(38,12),
        cpu_usage_cores_mean DECIMAL(38,12), cpu_request_utilization DOUBLE, data_source VARCHAR,
        adapter VARCHAR, role VARCHAR""",
    "resource_inventory_snapshot": """snapshot_date DATE, snapshot_at TIMESTAMPTZ,
        account_id VARCHAR, region VARCHAR, resource_type VARCHAR, resource_id VARCHAR,
        state VARCHAR, attachment_state VARCHAR, cloudformation_stack_id VARCHAR,
        data_source VARCHAR, adapter VARCHAR, role VARCHAR""",
    "finops_budgets": """period_month VARCHAR, scope_type VARCHAR, scope_id VARCHAR,
        budget_amount DECIMAL(38,12), currency VARCHAR, owner VARCHAR, source VARCHAR,
        effective_at TIMESTAMPTZ, data_source VARCHAR, adapter VARCHAR, role VARCHAR,
        cost_basis VARCHAR""",
}


def _cost_rows(dimension: str):
    rows, day = [], START
    while day <= CUTOFF:
        role = "train" if day.month == 11 else "test"
        groups = {}
        for account, service, amount in SERIES:
            key = {"service": (account, service), "account": (account,), "team": (account, None)}[
                dimension
            ]
            entry = groups.setdefault(key, [None, 0, 0, 0])
            entry[1] += 1
            if (account, service, day) == MISSING:
                entry[3] += 1
            else:
                entry[0] = (entry[0] or 0) + int(amount)
                entry[2] += 1
        for key, (cost, records, observed, missing) in groups.items():
            status = "missing" if not observed else "partial" if missing else "observed"
            rows.append((day, "synthetic", "synthetic", role, "USD", "unblended", key[0],
                         "demo-region", *key[1:], cost, records, observed, missing,
                         "2026-01-01 00:00:00+00", status, day.year, day.month))  # fmt: skip
        day += timedelta(days=1)
    return rows


def build_curated(root: Path, with_costs: bool = True, budget: str | None = "500") -> str:
    """Write a sealed snapshot under `root` and return its run id."""
    identity = {"fixture": "backend-tests", "with_costs": with_costs, "budget": budget}
    run_id = digest(json_bytes(identity))
    conn = duckdb.connect()
    conn.execute("SET TimeZone = 'UTC'")
    data = {
        "daily_cost_by_service": _cost_rows("service") if with_costs else [],
        "daily_cost_by_account": _cost_rows("account") if with_costs else [],
        "daily_cost_by_team": _cost_rows("team") if with_costs else [],
        "daily_k8s_usage": [(date(2025, 12, 1), "demo-cluster", "demo", "api", None, "3.125", "USD",
                             "allocated_estimate", "4", "1", 0.25, "synthetic", "opencost",
                             "fixture")],
        "resource_inventory_snapshot": [
            (date(2025, 12, 1), "2025-12-01 00:00:00+00", account, "demo-region",
             "AWS::EC2::Volume", f"vol-{account}", "available", None, None, "synthetic",
             "aws_boto3", "fixture") for account in ("acct-a", "acct-b")],
        "finops_budgets": [] if budget is None else [
            ("2025-12", "global", "*", budget, "USD", "test-owner", "test fixture",
             "2025-01-01 00:00:00+00", "synthetic", "synthetic", "timeline", "unblended")],
    }  # fmt: skip
    paths = {}
    for name, schema in SCHEMAS.items():
        conn.execute(f"CREATE TABLE {name} ({schema})")
        if data[name]:
            marks = ",".join("?" * len(data[name][0]))
            conn.executemany(f"INSERT INTO {name} VALUES ({marks})", data[name])
        target = root / "curated" / run_id / name
        target.mkdir(parents=True)
        partitioned = name.startswith("daily_cost") and data[name]
        if partitioned:
            conn.execute(f"COPY {name} TO '{target.as_posix()}' "
                         "(FORMAT PARQUET, PARTITION_BY (year, month))")  # fmt: skip
        else:
            conn.execute(f"COPY {name} TO '{(target / 'part-0.parquet').as_posix()}' "
                         "(FORMAT PARQUET)")  # fmt: skip
        paths[name] = f"curated/{run_id}/{name}"
    conn.close()
    runs = root / "runs" / run_id
    runs.mkdir(parents=True)
    (runs / "views.sql").write_bytes(VIEWS.read_bytes())
    (runs / "catalog.json").write_text("{}", encoding="utf-8")
    listed = [*paths.values(), f"runs/{run_id}/catalog.json", f"runs/{run_id}/views.sql"]
    report = {"status": "PASS", "run_id": run_id, "identity": identity, "curated_paths": paths,
              "artifacts": inventory(root, listed)}  # fmt: skip
    body = json_bytes(report)
    (runs / "quality_report.json").write_bytes(body)
    (runs / "COMPLETED").write_text(digest(body))
    return run_id


def build_ml(root: Path, curated_run_id: str, events: bool = True) -> str:
    """Write a sealed ML run with a flat 30-day forecast and two anomaly events."""
    run_id = hashlib.sha256(f"ml-{curated_run_id}-{events}".encode()).hexdigest()
    directory = root / "runs" / run_id
    directory.mkdir(parents=True)
    forecast = [
        {"generated_at": "2026-01-01T00:00:00Z",
         "target_date": (CUTOFF + timedelta(days=step)).isoformat(), "account_id": account,
         "service_name": service, "predicted_cost": f"{amount}.000000",
         "prediction_lower": f"{int(amount) - 1}.000000",
         "prediction_upper": f"{int(amount) + 1}.000000", "model_version": "fixture-model@test",
         "training_dataset_version": curated_run_id, "run_id": run_id, "data_source": "synthetic",
         "currency": "USD", "cost_basis": "unblended"}
        for step in range(1, 31) for account, service, amount in SERIES
    ]  # fmt: skip

    def event(index, day, account, service, actual, expected):
        return {"event_id": f"{index:032d}", "usage_date": day, "account_id": account,
                "service_name": service, "actual_cost": actual, "expected_cost": expected,
                "deviation": str(float(actual) - float(expected)), "deviation_pct": "150.000000",
                "anomaly_score": "9.000000", "severity": "high", "model_version": "fixture",
                "status": "open", "evidence": {"detector": "fixture"}, "run_id": run_id,
                "currency": "USD", "cost_basis": "unblended", "data_source": "synthetic"}  # fmt: skip

    anomalies = [event(1, "2025-11-20", "acct-a", "EC2", "25.000000", "10.000000"),
                 event(2, "2025-12-03", "acct-b", "EC2", "12.500000", "5.000000"),
                 event(3, "2025-12-20", "acct-a", "S3", "5.000000", "2.000000")] if events else []  # fmt: skip
    metric = {"wape": 0.1, "mae": 1.0, "rmse": 1.5, "mape": 0.1, "n": 10}
    score = {"precision": 1.0, "recall": 0.5, "f1": 0.667, "fp": 0, "labelled_anomalies": 2}
    summary = {
        "run_id": run_id, "generated_at": "2026-01-01T00:00:00Z", "label": "SYNTHETIC/DEMO",
        "identity": {"curated_run_id": curated_run_id, "cutoff": CUTOFF.isoformat()},
        "selection": {"selected_model": "fixture-model", "best_baseline": "baseline",
                      "advanced_model_beats_baseline": True},
        "test_global": {"fixture-model": metric, "baseline": {**metric, "wape": 0.2}},
        "interval_coverage": {"nominal": 0.8, "observed_test_coverage": 0.75, "n": 10},
        "forecast": {"model_version": "fixture-model@test", "rows": len(forecast)},
        "anomalies": {"events": len(anomalies),
                      "detectors": {"forecast_residual": {"threshold": 3.0, "test": score}}},
        "external_validation": "NOT_AVAILABLE",
    }  # fmt: skip
    (directory / "ml_forecast.json").write_text(json.dumps(forecast), encoding="utf-8")
    (directory / "ml_anomalies.json").write_text(json.dumps(anomalies), encoding="utf-8")
    (directory / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    sealed = hashlib.sha256(json.dumps(summary, sort_keys=True, default=str).encode()).hexdigest()
    (directory / "COMPLETED").write_text(sealed)
    return run_id


def environment(tmp_path: Path, **overrides) -> dict:
    """Environment for create_app() pointing at freshly built fixtures."""
    curated, ml = tmp_path / "curated-root", tmp_path / "ml-root"
    run_id = build_curated(curated, overrides.pop("with_costs", True),
                           overrides.pop("budget", "500"))  # fmt: skip
    ml_run = build_ml(ml, run_id, overrides.pop("events", True))
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({
        "token-admin-0123456789abcdef": {"user": "admin", "accounts": ["*"]},
        "token-analyst-a-0123456789ab": {"user": "analyst-a", "accounts": ["acct-a"]},
    }))  # fmt: skip
    return {"FINOPS_CURATED_ROOT": str(curated), "FINOPS_CURATED_RUN_ID": run_id,
            "FINOPS_ML_ROOT": str(ml), "FINOPS_ML_RUN_ID": ml_run, "FINOPS_ROLES": "train,test",
            "FINOPS_API_TOKENS_FILE": str(tokens), "FINOPS_AUTH_MODE": "local-demo",
            **overrides}  # fmt: skip


ADMIN = {"Authorization": "Bearer token-admin-0123456789abcdef"}
ANALYST_A = {"Authorization": "Bearer token-analyst-a-0123456789ab"}
