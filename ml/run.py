"""Run the local B06 experiment on one verified CURATED snapshot and archive everything.

Usage:
  python -m ml.run --curated-root .local/B05-output --curated-run-id <id> \
      --labels-root data/raw/cloud_costs/synthetic/synthetic --output .local/ml-output \
      --cutoff 2025-12-10
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from data.contracts import validate_record
from ml import MODEL_CODE_VERSION, anomalies, backtesting
from ml.dataset import Source, load_labels, load_series, role_bounds
from ml.forecasting import BASELINES, HORIZON, candidate_models


def _digest(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _money(value: float) -> str:
    return f"{value:.6f}"


def _write(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")


def forecast_records(frame, model, cutoff, offsets, identity, run_id, generated_at, source):
    """Exactly HORIZON target dates per series, trained on observations <= cutoff only."""
    history = frame[frame["usage_date"] <= cutoff]
    predicted = model.forecast(history, HORIZON)
    if predicted["target_date"].min() <= cutoff or predicted["predicted"].isna().any():
        raise ValueError("invalid production forecast")
    records = []
    for row in predicted.itertuples():
        account_id, service_name = row.series_id.split("|")
        low, high = offsets.get(row.series_id, (None, None))
        lower = min(row.predicted, row.predicted + low) if low is not None else None
        upper = max(row.predicted, row.predicted + high) if high is not None else None
        record = {
            "generated_at": generated_at,
            "target_date": row.target_date.isoformat(),
            "account_id": account_id,
            "service_name": service_name,
            "predicted_cost": _money(row.predicted),
            "prediction_lower": _money(lower) if lower is not None else None,
            "prediction_upper": _money(upper) if upper is not None else None,
            "model_version": f"{model.name}@{MODEL_CODE_VERSION}",
            "training_dataset_version": identity["curated_run_id"],
            "run_id": run_id,
            "data_source": source.data_source,
            "currency": source.currency,
            "cost_basis": source.cost_basis,
        }
        validate_record("ml_forecast", record)
        records.append(record)
    return records


def anomaly_records(scored, threshold, run_id, source, detector):
    """Out-of-sample flagged days (validation and test roles), one event per series/day."""
    flagged = scored[
        scored["role"].isin(["validation", "test"])
        & scored["score"].notna()
        & (scored["score"] >= threshold)
    ]
    records = []
    for row in flagged.sort_values(["usage_date", "series_id"]).itertuples():
        account_id, service_name = row.series_id.split("|")
        deviation = row.cost - row.expected
        pct = None if round(row.expected, 6) == 0 else 100 * deviation / row.expected
        record = {
            "event_id": _digest([run_id, row.series_id, row.usage_date])[:32],
            "usage_date": row.usage_date.isoformat(),
            "account_id": account_id,
            "service_name": service_name,
            "actual_cost": _money(row.cost),
            "expected_cost": _money(row.expected),
            "deviation": _money(deviation),
            "deviation_pct": _money(pct) if pct is not None else None,
            "anomaly_score": _money(row.score),
            "severity": anomalies.severity(pct),
            "model_version": f"{detector}@{MODEL_CODE_VERSION}",
            "status": "open",
            "evidence": {
                "detector": detector,
                "threshold": threshold,
                "expected_from": "one-step forecast using strictly earlier days",
                "role": row.role,
                "label": "SYNTHETIC/DEMO",
            },
            "run_id": run_id,
            "currency": source.currency,
            "cost_basis": source.cost_basis,
            "data_source": source.data_source,
        }
        validate_record("ml_anomalies", record)
        records.append(record)
    return records


def figures(directory: Path, predictions, scores, selection) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, muted, grid = "#191919", "#666666", "#e7e7e7"
    colors = {"actual": "#666666", "selected": "#257de0", "baseline": "#f47230"}
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    selected, baseline = selection["selected_model"], selection["best_baseline"]
    test = predictions[predictions["split"] == "test"]
    origin = test["origin"].min()
    fold = test[test["origin"] == origin]
    series = sorted(fold["series_id"].unique())
    fig, axes = plt.subplots(len(series), 1, figsize=(9, 2.2 * len(series)), sharex=True)
    for axis, sid in zip(axes, series, strict=True):
        part = fold[fold["series_id"] == sid]
        chosen = part[part["model"] == selected].sort_values("target_date")
        axis.plot(chosen["target_date"], chosen["actual"], color=colors["actual"], lw=2,
                  label="Observed (DEMO)")  # fmt: skip
        axis.plot(chosen["target_date"], chosen["predicted"], color=colors["selected"], lw=2,
                  label=f"Selected: {selected}")  # fmt: skip
        if baseline != selected:
            other = part[part["model"] == baseline].sort_values("target_date")
            axis.plot(other["target_date"], other["predicted"], color=colors["baseline"], lw=2,
                      label=f"Best baseline: {baseline}")  # fmt: skip
        axis.set_title(sid.replace("|", " / "), loc="left", fontsize=9, color=ink)
        axis.grid(axis="y", color=grid, lw=0.6)
        axis.tick_params(colors=muted, labelsize=8)
        for side in ("top", "right"):
            axis.spines[side].set_visible(False)
    handles, names = axes[0].get_legend_handles_labels()
    fig.suptitle(f"30-day forecast vs observed, first test fold (origin {origin}) - SYNTHETIC/DEMO",
                 fontsize=10, color=ink, x=0.01, ha="left")  # fmt: skip
    fig.legend(handles, names, fontsize=8, frameon=False, ncol=3, loc="upper left",
               bbox_to_anchor=(0.01, 0.975))  # fmt: skip
    fig.supylabel("Daily cost (USD, unblended)", fontsize=8, color=muted)
    fig.tight_layout(rect=(0, 0, 1, 0.955))
    fig.savefig(directory / "forecast_vs_actual.png", dpi=130)
    plt.close(fig)
    written.append("figures/forecast_vs_actual.png")

    names = sorted(scores, key=lambda name: scores[name]["test"]["global"]["wape"])
    fig, axis = plt.subplots(figsize=(8, 0.6 * len(names) + 1.4))
    values = [100 * scores[name]["test"]["global"]["wape"] for name in names]
    bars = axis.barh(names, values, color="#257de0", height=0.55)
    axis.bar_label(bars, fmt="%.1f %%", padding=4, fontsize=8, color=ink)
    axis.invert_yaxis()
    axis.set_xlabel("WAPE on test folds (lower is better)", fontsize=8, color=muted)
    axis.set_title("Model comparison, 30-day horizon - SYNTHETIC/DEMO", loc="left", fontsize=10)
    axis.tick_params(colors=muted, labelsize=8)
    axis.grid(axis="x", color=grid, lw=0.6)
    axis.set_axisbelow(True)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(directory / "model_comparison.png", dpi=130)
    plt.close(fig)
    written.append("figures/model_comparison.png")
    return written


def run(curated_root, curated_run_id, labels_root, output, cutoff=None, seed=42,
        source=Source()) -> dict:  # fmt: skip
    frame = load_series(curated_root, curated_run_id, source)
    bounds = role_bounds(frame)
    last_observed = frame.dropna(subset=["cost"])["usage_date"].max()
    cutoff = cutoff or last_observed
    if not bounds["train"][1] < cutoff <= frame["usage_date"].max():
        raise ValueError("cutoff must lie after the train split and inside the data")
    identity = {
        "curated_run_id": curated_run_id,
        "source": vars(source),
        "seed": seed,
        "horizon": HORIZON,
        "cutoff": cutoff.isoformat(),
        "code_version": MODEL_CODE_VERSION,
        "splits": {role: [a.isoformat(), b.isoformat()] for role, (a, b) in bounds.items()},
    }
    run_id = _digest(identity)
    directory = Path(output) / "runs" / run_id
    if (directory / "COMPLETED").exists():
        summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
        if (directory / "COMPLETED").read_text() != _digest(summary):
            raise ValueError("existing ML run is corrupt; refusing to overwrite")
        return {**summary, "replay": "REUSED"}
    if directory.exists():
        raise ValueError("incomplete ML run exists; inspect it or use another output root")
    directory.mkdir(parents=True)
    generated_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

    models = candidate_models(seed)
    validation, unavailable = backtesting.backtest(frame, models, bounds, "validation")
    usable = [model for model in models if model.name not in unavailable]
    scores = backtesting.score(validation)
    selection = backtesting.select_model(scores, BASELINES)
    # Test is scored only after the selection above is frozen.
    test, _ = backtesting.backtest(frame, usable, bounds, "test")
    predictions = pd.concat([validation, test], ignore_index=True)
    scores = backtesting.score(predictions)
    offsets = backtesting.interval_offsets(predictions, selection["selected_model"])
    coverage = backtesting.interval_coverage(predictions, selection["selected_model"], offsets)
    predictions.to_csv(directory / "predictions.csv", index=False, float_format="%.10f")

    chosen = next(model for model in usable if model.name == selection["selected_model"])
    forecast = forecast_records(frame, chosen, cutoff, offsets, identity, run_id, generated_at,
                                source)  # fmt: skip

    labels = load_labels(labels_root)
    detectors = {}
    scored = {
        "forecast_residual": anomalies.residual_scores(frame, seed),
        "isolation_forest": anomalies.isolation_forest_scores(frame, seed),
    }
    for name, table in scored.items():
        calibration = anomalies.calibrate(table, labels)
        detectors[name] = {
            **calibration,
            "validation": anomalies.evaluate(table, labels, calibration["threshold"], "validation"),
            "test": anomalies.evaluate(table, labels, calibration["threshold"], "test"),
        }
    events = anomaly_records(scored["forecast_residual"],
                             detectors["forecast_residual"]["threshold"], run_id, source,
                             "forecast_residual")  # fmt: skip

    comparison = pd.DataFrame(
        [
            {"model": name, "split": split, **{k: v for k, v in entry["global"].items()},
             "folds": entry["folds"]}
            for name, by_split in scores.items()
            for split, entry in by_split.items()
        ]
    ).sort_values(["split", "wape"])  # fmt: skip
    comparison.to_csv(directory / "comparison.csv", index=False)
    _write(directory / "config.json", identity)
    _write(directory / "metrics.json", {"scores": scores, "selection": selection,
                                        "intervals": {"offsets": offsets, "coverage": coverage},
                                        "unavailable_models": unavailable})  # fmt: skip
    _write(directory / "ml_forecast.json", forecast)
    _write(directory / "ml_anomalies.json", events)
    _write(directory / "anomaly_metrics.json", detectors)
    written = figures(directory / "figures", predictions, scores, selection)

    summary = {
        "run_id": run_id,
        "status": "COMPLETED",
        "label": "SYNTHETIC/DEMO",
        "generated_at": generated_at,
        "identity": identity,
        "last_observed_date": last_observed.isoformat(),
        "series": sorted(frame["series_id"].unique()),
        "selection": selection,
        "unavailable_models": unavailable,
        "test_global": {name: entry["test"]["global"] for name, entry in scores.items()},
        "validation_global": {name: e["validation"]["global"] for name, e in scores.items()},
        "interval_coverage": coverage,
        "forecast": {
            "rows": len(forecast),
            "first_target": min(r["target_date"] for r in forecast),
            "last_target": max(r["target_date"] for r in forecast),
            "model_version": forecast[0]["model_version"],
        },
        "anomalies": {"events": len(events), "detectors": detectors},
        "external_validation": "NOT_AVAILABLE (G01 open: no compatible audited public dataset)",
        "artifacts": ["config.json", "predictions.csv", "comparison.csv", "metrics.json",
                      "ml_forecast.json", "ml_anomalies.json", "anomaly_metrics.json", *written],
        "limits": [
            "Synthetic DEMO data: metrics do not validate behaviour on real AWS bills",
            "Synthetic injected labels do not validate detection of real incidents",
            "Small test sample; see labelled_anomalies in anomaly metrics",
        ],
    }  # fmt: skip
    _write(directory / "summary.json", summary)
    (directory / "COMPLETED").write_text(_digest(summary))
    return {**summary, "replay": "CREATED"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curated-root", required=True)
    parser.add_argument("--curated-run-id", required=True)
    parser.add_argument("--labels-root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cutoff", type=date.fromisoformat)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        summary = run(args.curated_root, args.curated_run_id, args.labels_root, args.output,
                      args.cutoff, args.seed)  # fmt: skip
    except (ValueError, OSError) as exc:
        parser.exit(2, f"ML run refused: {exc}\n")
    keys = ("run_id", "replay", "label", "selection", "unavailable_models", "test_global",
            "interval_coverage", "forecast", "anomalies")  # fmt: skip
    json.dump({key: summary[key] for key in keys}, sys.stdout, indent=2, default=str)


if __name__ == "__main__":
    main()


__all__ = ["run", "forecast_records", "anomaly_records", "timedelta"]
