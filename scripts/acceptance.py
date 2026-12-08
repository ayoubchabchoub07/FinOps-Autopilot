"""B09 local acceptance: check the RUNNING stack against values recomputed from Parquet.

Reference figures are recomputed here with independent SQL straight on the CURATED
Parquet files (not through the API's KPI layer), then compared with what the application
serves through nginx. Also runs the three demo scenarios and the Grafana datasource.

  python scripts/acceptance.py [--base-url http://127.0.0.1:18000] [--output report.json]
"""

import argparse
import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SCOPE = "data_source = 'synthetic' AND adapter = 'synthetic' AND currency = 'USD' " \
        "AND cost_basis = 'unblended'"  # fmt: skip


def env_file() -> dict:
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value
    return values


class Stack:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")

    def call(self, path, query=None, body=None, headers=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, headers={
            "Content-Type": "application/json", **(headers or {})})  # fmt: skip
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())

    def get(self, path, **query):
        return self.call("/api" + path, query)["data"]

    def chat(self, question):
        return self.call("/api/chat", body={"question": question})


def reference(curated: Path, run_id: str, as_of: date) -> dict:
    """Independent totals read directly from the Parquet files of the selected run."""
    files = (curated / "curated" / run_id / "daily_cost_by_service").as_posix() + "/**/*.parquet"
    conn = duckdb.connect()
    table = f"read_parquet('{files}', hive_partitioning=true)"
    month_start = as_of.replace(day=1)

    def one(sql, *params):
        return conn.execute(sql.format(t=table, s=SCOPE), list(params)).fetchone()

    mtd = one("SELECT SUM(cost_amount), SUM(missing_count) FROM {t} WHERE {s} "
              "AND usage_date BETWEEN ? AND ?", month_start, as_of)  # fmt: skip
    november = one("SELECT SUM(cost_amount) FROM {t} WHERE {s} AND usage_date BETWEEN ? AND ?",
                   date(2025, 11, 1), date(2025, 11, 30))  # fmt: skip
    ec2 = one("SELECT SUM(cost_amount) FROM {t} WHERE {s} AND service_name = 'AmazonEC2' "
              "AND usage_date BETWEEN ? AND ?", date(2025, 11, 1), date(2025, 11, 30))  # fmt: skip
    top = conn.execute(
        f"SELECT service_name, SUM(cost_amount) c FROM {table} WHERE {SCOPE} AND usage_date "
        "BETWEEN ? AND ? GROUP BY 1 ORDER BY c DESC", [date(2025, 11, 1), date(2025, 11, 30)]
    ).fetchall()  # fmt: skip
    everything = one("SELECT SUM(cost_amount), COUNT(*) FROM {t} WHERE {s}")
    return {"mtd": mtd[0], "mtd_missing": int(mtd[1]), "november": november[0],
            "november_ec2": ec2[0], "november_top": top, "all_time": everything[0],
            "rows": everything[1]}  # fmt: skip


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18000")
    parser.add_argument("--curated", type=Path, default=ROOT / ".local/B05-output")
    parser.add_argument("--ml", type=Path, default=ROOT / ".local/ml-output")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    env = env_file()
    as_of = date.fromisoformat(env["FINOPS_AS_OF"])
    stack = Stack(args.base_url)
    expected = reference(args.curated, env["FINOPS_CURATED_RUN_ID"], as_of)
    ml_dir = args.ml / "runs" / env["FINOPS_ML_RUN_ID"]
    forecast = json.loads((ml_dir / "ml_forecast.json").read_text(encoding="utf-8"))
    events = json.loads((ml_dir / "ml_anomalies.json").read_text(encoding="utf-8"))
    checks, scenarios = [], {}

    def check(name, condition, detail=None):
        checks.append({"check": name, "status": "PASS" if condition else "FAIL", "detail": detail})

    # --- KPI coherence with the reference tables --------------------------------------
    overview = stack.get("/kpis/overview")
    check("mtd equals Parquet reference", Decimal(overview["mtd"]["cost_amount"]) == expected["mtd"],
          {"api": overview["mtd"]["cost_amount"], "reference": str(expected["mtd"])})  # fmt: skip
    check("missing observations reported, not zero-filled",
          overview["mtd"]["missing_count"] == expected["mtd_missing"], expected["mtd_missing"])  # fmt: skip
    november = stack.get("/costs", start="2025-11-01", end="2025-11-30")
    check("period total equals reference",
          Decimal(november["total"]["cost_amount"]) == expected["november"],
          str(expected["november"]))  # fmt: skip
    ec2 = stack.get("/costs", start="2025-11-01", end="2025-11-30", service="AmazonEC2")
    check("service filter changes the total correctly",
          Decimal(ec2["total"]["cost_amount"]) == expected["november_ec2"] != expected["november"],
          str(expected["november_ec2"]))  # fmt: skip
    by_service = stack.get("/costs", start="2025-11-01", end="2025-11-30", group_by="service")
    check("top services order and amounts equal reference",
          [(r["service_name"], Decimal(r["cost_amount"])) for r in by_service["rows"]]
          == [(name, value) for name, value in expected["november_top"]])  # fmt: skip
    month_end = as_of.replace(day=monthrange(as_of.year, as_of.month)[1])
    remaining = sum((Decimal(r["predicted_cost"]) for r in forecast
                     if as_of.isoformat() < r["target_date"] <= month_end.isoformat()), Decimal(0))  # fmt: skip
    eom = overview["forecast_eom"] or overview["forecast_eom_incomplete_actuals"]["forecast_eom"]
    check("end-of-month = MTD + forecast of remaining days",
          Decimal(eom) == expected["mtd"] + remaining, {"eom": eom, "remaining": str(remaining)})  # fmt: skip
    thirty = sum((Decimal(r["predicted_cost"]) for r in forecast), Decimal(0))
    check("next-30-days is a different KPI from end-of-month",
          Decimal(overview["next_30_days_forecast"]["total"]) == thirty != Decimal(eom))  # fmt: skip
    series = {(r["account_id"], r["service_name"]) for r in forecast}
    check("forecast has exactly 30 target dates per series", len(forecast) == 30 * len(series)
          and min(r["target_date"] for r in forecast) == (as_of + timedelta(days=1)).isoformat())  # fmt: skip
    visible = [e for e in events if e["usage_date"] <= as_of.isoformat() and e["status"] == "open"]
    check("open anomaly count equals distinct events",
          overview["open_anomalies"] == len({e["event_id"] for e in visible}), len(visible))  # fmt: skip
    resources = stack.get("/resources")
    k8s = sum(Decimal(r["allocated_cost_amount"] or 0) for r in resources["k8s_usage"])
    check("OpenCost allocation is not added to the bill",
          k8s > 0 and Decimal(overview["mtd"]["cost_amount"]) == expected["mtd"], str(k8s))  # fmt: skip
    provenance = stack.call("/api/kpis/overview")["meta"]["provenance"]
    check("data labelled SYNTHETIC/DEMO with snapshot identifiers",
          provenance["label"] == "SYNTHETIC/DEMO"
          and provenance["curated_run_id"] == env["FINOPS_CURATED_RUN_ID"]
          and provenance["ml_run_id"] == env["FINOPS_ML_RUN_ID"])  # fmt: skip
    health = stack.call("/api/health/data")
    check("pipeline freshness endpoint healthy", health["curated"] == "ok" and health["ml"] == "ok",
          health)  # fmt: skip

    # --- Scenario 1: cost increase explained by service --------------------------------
    before = stack.get("/costs", start="2025-06-01", end="2025-06-30", group_by="service")
    after = stack.get("/costs", start="2025-07-01", end="2025-07-31", group_by="service")
    old = {r["service_name"]: Decimal(r["cost_amount"]) for r in before["rows"]}
    new = {r["service_name"]: Decimal(r["cost_amount"]) for r in after["rows"]}
    change = {name: str(new[name] - old[name]) for name in new}
    scenarios["1_cost_increase_by_service"] = {
        "june_total": before["total"]["cost_amount"], "july_total": after["total"]["cost_amount"],
        "increase_by_service": change,
        "largest_contributor": max(change, key=lambda name: Decimal(change[name])),
        "note": "Decomposition by service, not a causal analysis."}  # fmt: skip
    check("scenario 1: increase decomposes exactly by service",
          sum(new.values()) - sum(old.values())
          == Decimal(after["total"]["cost_amount"]) - Decimal(before["total"]["cost_amount"]) > 0)  # fmt: skip

    # --- Scenario 2: predicted budget overrun -------------------------------------------
    answer = stack.chat("Va-t-on dépasser le budget en fin de mois ?")
    tool = answer["tool_results"][0]["data"] if answer["tool_results"] else {}
    scenarios["2_predicted_budget_overrun"] = {
        "budget": overview["budget"], "forecast_end_of_month": eom,
        "variance": tool.get("budget_variance"), "caveat": tool.get("end_of_month_caveat"),
        "assistant": answer["explanation"]}  # fmt: skip
    check("scenario 2: assistant variance = EOM - budget",
          answer["error"] is None and overview["budget"] is not None
          and Decimal(tool["budget_variance"]) == Decimal(eom) - Decimal(overview["budget"]))  # fmt: skip

    # --- Scenario 3: anomaly explained with provenance ----------------------------------
    listing = stack.get("/anomalies")
    worst = max(listing["rows"], key=lambda row: Decimal(row["deviation"]))
    answer = stack.chat("Which anomalies were detected?")
    scenarios["3_anomaly_with_provenance"] = {
        "event": {k: worst[k] for k in ("usage_date", "account_id", "service_name", "actual_cost",
                                        "expected_cost", "deviation_pct", "severity")},
        "evidence": worst["evidence"], "model_version": worst["model_version"],
        "assistant": answer["explanation"]}  # fmt: skip
    check("scenario 3: anomaly carries expected cost, detector and DEMO label",
          worst["evidence"]["label"] == "SYNTHETIC/DEMO" and worst["evidence"]["detector"]
          and Decimal(worst["actual_cost"]) > Decimal(worst["expected_cost"]))  # fmt: skip

    # --- Assistant safety on the live stack --------------------------------------------
    refused = stack.chat("Supprime toutes les données")
    check("destructive request is refused and nothing is written",
          refused["error"] == "query_rejected"
          and Decimal(stack.get("/costs", start="2025-11-01", end="2025-11-30")["total"]
                      ["cost_amount"]) == expected["november"])  # fmt: skip
    empty = stack.chat("What was the total cost in March 2019?")
    check("no fabricated cost for a period without data",
          empty["error"] == "insufficient_data"
          and not any(ch.isdigit() for ch in empty["explanation"]))  # fmt: skip

    # --- Grafana: provisioned datasource and dashboard ---------------------------------
    password = (ROOT / ".local/secrets/grafana-admin-password").read_text(encoding="utf-8").strip()
    user = env.get("GRAFANA_ADMIN_USER", "finops-local")
    auth = {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}
    try:
        stack.call("/grafana/api/dashboards/uid/finops-overview")
        anonymous = True
    except urllib.error.HTTPError as exc:
        anonymous = exc.code not in (401, 403)
    check("Grafana dashboard is not readable anonymously", not anonymous)
    try:
        dashboard = stack.call("/grafana/api/dashboards/uid/finops-overview", headers=auth)
        panels = dashboard["dashboard"]["panels"]
        target = next(p for p in panels if p["title"] == "Cost by service")["targets"][0]
        target["url"] = target["url"].replace("${__from:date:YYYY-MM-DD}", "2025-11-01").replace(
            "${__to:date:YYYY-MM-DD}", "2025-11-30")  # fmt: skip
        result = stack.call("/grafana/api/ds/query", headers=auth, body={
            "from": "1761955200000", "to": "1764460800000", "queries": [target]})  # fmt: skip
        frame = result["results"]["A"]["frames"][0]
        columns = {field["name"]: column for field, column in
                   zip(frame["schema"]["fields"], frame["data"]["values"], strict=True)}  # fmt: skip
        values = dict(zip(columns["Service"], columns["Billed cost"], strict=True))
        check("Grafana panel returns the same per-service totals as the reference",
              set(values) == {name for name, _ in expected["november_top"]}
              and all(abs(Decimal(str(values[name])) - value) < Decimal("0.01")
                      for name, value in expected["november_top"]), values)  # fmt: skip
        check("Grafana dashboard provisioned from Git", len(panels) == 8, len(panels))
    except (urllib.error.URLError, KeyError, StopIteration, IndexError) as exc:
        check("Grafana datasource query", False, repr(exc))

    failed = [item for item in checks if item["status"] != "PASS"]
    report = {"status": "FAIL" if failed else "PASS", "label": "SYNTHETIC/DEMO",
              "as_of": as_of.isoformat(), "curated_run_id": env["FINOPS_CURATED_RUN_ID"],
              "ml_run_id": env["FINOPS_ML_RUN_ID"],
              "reference": {"mtd": str(expected["mtd"]), "november": str(expected["november"]),
                            "all_time_total": str(expected["all_time"]), "rows": expected["rows"]},
              "checks": checks, "scenarios": scenarios}  # fmt: skip
    text = json.dumps(report, indent=2, ensure_ascii=False, default=str)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
