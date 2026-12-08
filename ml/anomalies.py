"""Spend anomalies: forecast residuals vs Isolation Forest, thresholds calibrated off-test.

Both detectors score upward deviations of a day's cost from what past data suggested.
Synthetic labels are used only to calibrate on validation and to score on test.
"""

import numpy as np
import pandas as pd

from ml.features import build_matrix
from ml.forecasting import XGBoostModel
from ml.metrics import classification_metrics

IFOREST_FEATURES = ["ratio_median_7", "ratio_lag_7", "rel_dev_mean_30", "dow"]


def residual_scores(frame: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """One-step expected cost from a model trained on the train role only.

    score = (actual - expected) / robust scale, the scale being 1.4826 * MAD of the
    series' own training residuals.
    """
    train = frame[frame["role"] == "train"]
    model = XGBoostModel(seed).fit(train)
    scored = model.one_step(frame).merge(
        frame[["series_id", "usage_date", "role"]], on=["series_id", "usage_date"]
    )
    scored["residual"] = scored["cost"] - scored["expected"]
    scales = {}
    for sid, part in scored[scored["role"] == "train"].groupby("series_id"):
        residual = part["residual"].dropna()
        mad = float(np.median(np.abs(residual - np.median(residual))))
        scales[sid] = max(1.4826 * mad, 1e-9)
    scored["score"] = scored["residual"] / scored["series_id"].map(scales)
    return scored


def isolation_forest_scores(frame: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Isolation Forest on ratios of the day's cost to strictly past statistics."""
    from sklearn.ensemble import IsolationForest

    codes = {sid: i for i, sid in enumerate(sorted(frame["series_id"].unique()))}
    matrix = build_matrix(frame, codes).merge(
        frame[["series_id", "usage_date", "role"]], on=["series_id", "usage_date"]
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        matrix["ratio_median_7"] = matrix["cost"] / matrix["roll_median_7"]
        matrix["ratio_lag_7"] = matrix["cost"] / matrix["lag_7"]
        matrix["rel_dev_mean_30"] = (matrix["cost"] - matrix["roll_mean_30"]) / matrix[
            "roll_mean_30"
        ]
    usable = matrix.replace([np.inf, -np.inf], np.nan).dropna(subset=["cost"]).copy()
    usable[IFOREST_FEATURES] = usable[IFOREST_FEATURES].fillna(1.0)
    forest = IsolationForest(n_estimators=200, random_state=seed, contamination="auto")
    forest.fit(usable.loc[usable["role"] == "train", IFOREST_FEATURES])
    usable["score"] = -forest.score_samples(usable[IFOREST_FEATURES])
    result = matrix[["series_id", "usage_date", "role", "cost"]].merge(
        usable[["series_id", "usage_date", "score"]], on=["series_id", "usage_date"], how="left"
    )
    result["expected"] = matrix["roll_median_7"].to_numpy()
    return result


def calibrate(scored: pd.DataFrame, labels: pd.DataFrame) -> dict:
    """Threshold with the best F1 on validation; smallest such threshold on ties."""
    joined = _labelled(scored, labels, "validation")
    best = None
    for threshold in sorted(joined["score"].unique()):
        result = classification_metrics(joined["is_anomaly"], joined["score"] >= threshold)
        f1 = result["f1"] or 0.0
        if best is None or f1 > best[0]:
            best = (f1, float(threshold))
    return {"threshold": best[1], "validation_f1": best[0], "calibrated_on": "validation"}


def evaluate(scored: pd.DataFrame, labels: pd.DataFrame, threshold: float, role="test") -> dict:
    joined = _labelled(scored, labels, role)
    result = classification_metrics(joined["is_anomaly"], joined["score"] >= threshold)
    result["scored_days"] = len(joined)
    result["labelled_anomalies"] = int(joined["is_anomaly"].sum())
    result["unscored_unknown_cost_days"] = int(
        scored[(scored["role"] == role) & scored["score"].isna()].shape[0]
    )
    return result


def _labelled(scored, labels, role):
    subset = scored[(scored["role"] == role) & scored["score"].notna()]
    joined = subset.merge(labels, on=["series_id", "usage_date"], how="left")
    if joined["is_anomaly"].isna().any():
        raise ValueError("a scored day has no label")
    joined["is_anomaly"] = joined["is_anomaly"].astype(bool)
    return joined


def severity(deviation_pct: float | None) -> str:
    if deviation_pct is None:
        return "medium"
    for limit, name in ((200, "critical"), (100, "high"), (50, "medium")):
        if deviation_pct >= limit:
            return name
    return "low"
