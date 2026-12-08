"""Generate the versioned Grafana dashboard JSON (kept in Git) from one small description.

Every panel reads the FastAPI service, so Grafana shows exactly the KPI definitions of
data/analytics/kpis.py and never recomputes them. Run: python scripts/build_dashboards.py
"""

import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[1] / "grafana/dashboards/finops-overview.json"
DATASOURCE = {"type": "yesoreyeram-infinity-datasource", "uid": "finops-api"}
RANGE = "start=${__from:date:YYYY-MM-DD}&end=${__to:date:YYYY-MM-DD}"


def query(url, root, columns):
    return {
        "refId": "A", "datasource": DATASOURCE, "type": "json", "source": "url",
        "format": "table", "parser": "backend", "url": url, "url_options": {"method": "GET"},
        "root_selector": root,
        "columns": [{"selector": s, "text": t, "type": k} for s, t, k in columns],
    }  # fmt: skip


def panel(panel_id, title, kind, grid, target, description, unit="currencyUSD", options=None):
    return {
        "id": panel_id, "title": title, "type": kind, "datasource": DATASOURCE,
        "gridPos": dict(zip("xywh", grid, strict=True)), "description": description,
        "targets": [target], "options": options or {},
        "fieldConfig": {"defaults": {"unit": unit, "noValue": "N/A"}, "overrides": []},
    }  # fmt: skip


def stat(panel_id, title, x, selector, description, unit="currencyUSD"):
    return panel(panel_id, title, "stat", (x, 0, 6, 4),
                 query("/kpis/overview", "data", [(selector, title, "number")]), description, unit,
                 {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                  "colorMode": "none", "graphMode": "none"})  # fmt: skip


def build() -> dict:
    panels = [
        stat(1, "Month-to-date spend", 0, "mtd.cost_amount",
             "Billed cost from the 1st of the month to the last observed date."),
        stat(2, "Forecast end of month (estimate)", 6,
             "forecast_eom_incomplete_actuals.forecast_eom",
             "MTD + forecast of the remaining days. Shown here as an estimate when some "
             "observations are missing; the strict KPI is in the web application."),
        stat(3, "Monthly budget", 12, "budget", "Comparable budget from the versioned config."),
        stat(4, "Open anomalies", 18, "open_anomalies", "Distinct events with status open.",
             "none"),
        panel(5, "Daily billed cost", "timeseries", (0, 4, 16, 9),
              query(f"/costs?{RANGE}&group_by=day&page_size=1000", "data.rows",
                    [("usage_date", "Date", "timestamp"), ("cost_amount", "Billed cost", "number")]),
              "Days with a missing observation are gaps, never zero.",
              options={"legend": {"showLegend": False}, "tooltip": {"mode": "single"}}),
        panel(6, "Cost by service", "barchart", (16, 4, 8, 9),
              query(f"/costs?{RANGE}&group_by=service", "data.rows",
                    [("service_name", "Service", "string"), ("cost_amount", "Billed cost", "number")]),
              "Billed cost per service over the selected range. OpenCost is never added.",
              options={"orientation": "horizontal", "legend": {"showLegend": False},
                       "xField": "Service"}),
        panel(7, "30-day forecast (selected model)", "timeseries", (0, 13, 16, 9),
              query("/forecast", "data.forecast",
                    [("target_date", "Date", "timestamp"), ("predicted_cost", "Forecast", "number"),
                     ("prediction_lower", "Lower", "number"),
                     ("prediction_upper", "Upper", "number")]),
              "Predictions generated at the forecast cutoff; widen the time range to see them.",
              options={"legend": {"showLegend": True}, "tooltip": {"mode": "multi"}}),
        panel(8, "Detected anomalies", "table", (16, 13, 8, 9),
              query("/anomalies?page_size=200", "data.rows",
                    [("usage_date", "Date", "string"), ("service_name", "Service", "string"),
                     ("actual_cost", "Actual", "number"), ("expected_cost", "Expected", "number"),
                     ("severity", "Severity", "string")]),
              "Events from the forecast-residual detector (synthetic labels only)."),
    ]  # fmt: skip
    return {
        "uid": "finops-overview", "title": "FinOps overview (SYNTHETIC/DEMO)", "version": 1,
        "schemaVersion": 39, "editable": False, "tags": ["finops", "demo"],
        "timezone": "utc", "refresh": "",
        "time": {"from": "2025-09-01T00:00:00Z", "to": "2026-01-10T00:00:00Z"},
        "annotations": {"list": []}, "templating": {"list": []},
        "description": "All figures come from the local FastAPI service on SYNTHETIC/DEMO data.",
        "panels": panels,
    }  # fmt: skip


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(OUTPUT.parents[2])}")


if __name__ == "__main__":
    main()
