"""Forecast models sharing one interface: history up to an origin -> next `horizon` days.

A model only receives rows dated on or before the origin. Unknown days stay NaN.
"""

import logging
from datetime import timedelta

import numpy as np
import pandas as pd

from ml.features import FEATURES, calendar_features, past_features

HORIZON = 30


def _targets(history: pd.DataFrame, horizon: int):
    origin = history["usage_date"].max()
    return [origin + timedelta(days=step) for step in range(1, horizon + 1)]


def _frame(rows):
    return pd.DataFrame(rows, columns=["series_id", "target_date", "predicted", "lower", "upper"])


def _known(values: np.ndarray) -> np.ndarray:
    return values[~np.isnan(values)]


class NaiveLast:
    name = "baseline_naive_last"

    def forecast(self, history, horizon=HORIZON):
        rows = []
        for sid, group in history.groupby("series_id"):
            known = _known(group.sort_values("usage_date")["cost"].to_numpy(dtype=float))
            value = known[-1] if len(known) else np.nan
            rows += [(sid, day, value, np.nan, np.nan) for day in _targets(history, horizon)]
        return _frame(rows)


class SeasonalNaive:
    """Most recent observed value of the same weekday (searching back up to 8 weeks)."""

    name = "baseline_seasonal_naive_7"

    def forecast(self, history, horizon=HORIZON):
        rows = []
        for sid, group in history.groupby("series_id"):
            by_day = dict(zip(group["usage_date"], group["cost"].astype(float), strict=True))
            for day in _targets(history, horizon):
                value, probe = np.nan, day - timedelta(days=7)
                for _ in range(8 + horizon // 7 + 1):
                    candidate = by_day.get(probe, np.nan)
                    if not np.isnan(candidate):
                        value = candidate
                        break
                    probe -= timedelta(days=7)
                rows.append((sid, day, value, np.nan, np.nan))
        return _frame(rows)


class MovingAverage:
    name = "baseline_moving_average_28"

    def forecast(self, history, horizon=HORIZON):
        rows = []
        for sid, group in history.groupby("series_id"):
            known = _known(group.sort_values("usage_date")["cost"].to_numpy(dtype=float)[-28:])
            value = float(known.mean()) if len(known) else np.nan
            rows += [(sid, day, value, np.nan, np.nan) for day in _targets(history, horizon)]
        return _frame(rows)


class ProphetModel:
    """One additive model per series: trend with changepoints + weekly seasonality."""

    name = "prophet"

    def __init__(self, seed: int = 42):
        self.seed = seed

    def forecast(self, history, horizon=HORIZON):
        from prophet import Prophet  # optional heavy dependency, imported on use

        logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
        logging.getLogger("prophet").setLevel(logging.WARNING)
        rows = []
        targets = _targets(history, horizon)
        for sid, group in history.groupby("series_id"):
            train = group.dropna(subset=["cost"])
            data = pd.DataFrame(
                {"ds": pd.to_datetime(train["usage_date"]), "y": train["cost"].astype(float)}
            )
            model = Prophet(
                weekly_seasonality=True,
                yearly_seasonality=False,
                daily_seasonality=False,
                interval_width=0.8,
                uncertainty_samples=200,
            )
            np.random.seed(self.seed)
            model.fit(data, seed=self.seed)
            np.random.seed(self.seed)
            predicted = model.predict(pd.DataFrame({"ds": pd.to_datetime(targets)}))
            for day, row in zip(targets, predicted.itertuples(), strict=True):
                rows.append((sid, day, row.yhat, row.yhat_lower, row.yhat_upper))
        return _frame(rows)


class XGBoostModel:
    """One global gradient-boosted model, recursive multi-step forecast.

    Recursion feeds the model its own predictions for future lags; no future actual is read.
    """

    name = "xgboost"

    def __init__(self, seed: int = 42):
        self.seed = seed

    def fit(self, history):
        from xgboost import XGBRegressor

        from ml.features import build_matrix

        self.codes = {sid: i for i, sid in enumerate(sorted(history["series_id"].unique()))}
        matrix = build_matrix(history, self.codes).dropna(subset=["cost"])
        self.model = XGBRegressor(
            n_estimators=300,
            max_depth=4,
            learning_rate=0.05,
            subsample=1.0,
            colsample_bytree=1.0,
            random_state=self.seed,
            n_jobs=1,
            tree_method="hist",
        )
        self.model.fit(matrix[FEATURES], matrix["cost"])
        return self

    def one_step(self, frame):
        """Expected cost of each day from true past observations only (anomaly residuals)."""
        from ml.features import build_matrix

        matrix = build_matrix(frame, self.codes)
        matrix["expected"] = self.model.predict(matrix[FEATURES])
        return matrix[["series_id", "usage_date", "cost", "expected"]]

    def forecast(self, history, horizon=HORIZON):
        self.fit(history)
        rows = []
        targets = _targets(history, horizon)
        for sid, group in history.groupby("series_id"):
            values = group.sort_values("usage_date")["cost"].to_numpy(dtype=float)
            for day in targets:
                features = {
                    **past_features(values, len(values)),
                    **calendar_features(day),
                    "series_code": self.codes[sid],
                }
                value = float(self.model.predict(pd.DataFrame([features])[FEATURES])[0])
                values = np.append(values, value)
                rows.append((sid, day, value, np.nan, np.nan))
        return _frame(rows)


def candidate_models(seed: int = 42):
    return [NaiveLast(), SeasonalNaive(), MovingAverage(), ProphetModel(seed), XGBoostModel(seed)]


BASELINES = {NaiveLast.name, SeasonalNaive.name, MovingAverage.name}
