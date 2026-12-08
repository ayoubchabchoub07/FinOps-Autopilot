"""Rolling-origin backtesting on chronological splits, horizon 30 days.

Selection uses validation folds only; the final test split is scored once, after selection.
"""

from datetime import timedelta

import pandas as pd

from ml.forecasting import HORIZON
from ml.metrics import forecast_metrics


def fold_origins(bounds, split: str, horizon: int = HORIZON, step: int = 21):
    """Origins whose whole horizon lies inside `split` (targets start at split start)."""
    start, end = bounds[split]
    origin, origins = start - timedelta(days=1), []
    while origin + timedelta(days=horizon) <= end:
        origins.append(origin)
        origin += timedelta(days=step)
    if not origins:
        raise ValueError(f"{split} is shorter than one {horizon}-day horizon")
    return origins


def backtest(frame: pd.DataFrame, models, bounds, split: str, horizon: int = HORIZON):
    """Return (predictions, unavailable) — a model that cannot run is reported, not faked."""
    actuals = frame[["series_id", "usage_date", "cost"]].rename(
        columns={"usage_date": "target_date", "cost": "actual"}
    )
    parts, unavailable = [], {}
    for origin in fold_origins(bounds, split, horizon):
        history = frame[frame["usage_date"] <= origin]
        if history["usage_date"].max() != origin:
            raise ValueError("history must end exactly at the fold origin")
        for model in models:
            if model.name in unavailable:
                continue
            try:
                predicted = model.forecast(history, horizon)
            except ImportError as exc:
                unavailable[model.name] = f"dependency not installed: {exc}"
                continue
            if predicted["target_date"].min() <= origin:
                raise ValueError("forecast target on or before origin")
            merged = predicted.merge(actuals, on=["series_id", "target_date"], how="left")
            merged["model"], merged["split"], merged["origin"] = model.name, split, origin
            merged["horizon_step"] = [(d - origin).days for d in merged["target_date"]]
            parts.append(merged)
    columns = ["model", "split", "origin", "series_id", "target_date", "horizon_step",
               "actual", "predicted", "lower", "upper"]  # fmt: skip
    return pd.concat(parts, ignore_index=True)[columns], unavailable


def score(predictions: pd.DataFrame) -> dict:
    """Global and per-series metrics for each model and split."""
    result = {}
    for (model, split), group in predictions.groupby(["model", "split"]):
        entry = result.setdefault(model, {}).setdefault(split, {})
        entry["global"] = forecast_metrics(group["actual"], group["predicted"])
        entry["folds"] = int(group["origin"].nunique())
        entry["by_series"] = {
            sid: forecast_metrics(part["actual"], part["predicted"])
            for sid, part in group.groupby("series_id")
        }
    return result


def select_model(scores: dict, baselines: set[str]) -> dict:
    """Lowest validation WAPE wins; ties go to the simpler (baseline) model."""
    ranking = sorted(
        ((entry["validation"]["global"]["wape"], name not in baselines, name)
         for name, entry in scores.items() if "validation" in entry),
    )  # fmt: skip
    if not ranking:
        raise ValueError("no model was evaluated on validation")
    best_baseline = next(row for row in ranking if not row[1])
    winner = ranking[0]
    return {
        "criterion": "lowest mean validation WAPE over rolling-origin folds (30-day horizon)",
        "selected_model": winner[2],
        "selected_validation_wape": winner[0],
        "best_baseline": best_baseline[2],
        "best_baseline_validation_wape": best_baseline[0],
        "advanced_model_beats_baseline": bool(winner[1]),
        "validation_ranking": [{"model": name, "wape": wape} for wape, _, name in ranking],
    }


def interval_offsets(predictions: pd.DataFrame, model: str, low=0.1, high=0.9) -> dict:
    """Empirical residual quantiles per series from validation folds of the selected model."""
    subset = predictions[(predictions["model"] == model) & (predictions["split"] == "validation")]
    subset = subset.dropna(subset=["actual"])
    residual = subset["actual"] - subset["predicted"]
    return {
        sid: (float(part.quantile(low)), float(part.quantile(high)))
        for sid, part in residual.groupby(subset["series_id"])
    }


def interval_coverage(predictions: pd.DataFrame, model: str, offsets: dict) -> dict:
    """Share of test actuals inside the validation-calibrated band (nominal 80 %)."""
    subset = predictions[(predictions["model"] == model) & (predictions["split"] == "test")]
    subset = subset.dropna(subset=["actual"])
    inside = [
        row.predicted + offsets[row.series_id][0] <= row.actual
        <= row.predicted + offsets[row.series_id][1]
        for row in subset.itertuples()
    ]  # fmt: skip
    return {"nominal": 0.8, "n": len(inside),
            "observed_test_coverage": (sum(inside) / len(inside)) if inside else None}  # fmt: skip
