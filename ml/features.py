"""Leak-free features: every value at date t only uses observations strictly before t."""

import numpy as np
import pandas as pd

LAGS = (1, 7, 30)
WINDOWS = (7, 30)
FEATURES = [
    *[f"lag_{lag}" for lag in LAGS],
    *[f"roll_mean_{window}" for window in WINDOWS],
    "roll_median_7",
    "dow",
    "dom",
    "month",
    "series_code",
]


def past_features(values: np.ndarray, index: int) -> dict[str, float]:
    """Features for position `index` from values[:index] only (NaN = unknown)."""
    history = values[:index]
    row = {}
    for lag in LAGS:
        row[f"lag_{lag}"] = history[-lag] if len(history) >= lag else np.nan
    for window in WINDOWS:
        tail = history[-window:]
        tail = tail[~np.isnan(tail)]
        row[f"roll_mean_{window}"] = float(tail.mean()) if len(tail) else np.nan
    tail = history[-7:]
    tail = tail[~np.isnan(tail)]
    row["roll_median_7"] = float(np.median(tail)) if len(tail) else np.nan
    return row


def calendar_features(day) -> dict[str, int]:
    return {"dow": day.weekday(), "dom": day.day, "month": day.month}


def build_matrix(frame: pd.DataFrame, codes: dict[str, int]) -> pd.DataFrame:
    """Supervised rows (one per series/day) with the target `cost` and past-only features."""
    rows = []
    for sid, group in frame.groupby("series_id"):
        group = group.sort_values("usage_date")
        values = group["cost"].to_numpy(dtype=float)
        for index, day in enumerate(group["usage_date"]):
            rows.append(
                {
                    "series_id": sid,
                    "usage_date": day,
                    "cost": values[index],
                    **past_features(values, index),
                    **calendar_features(day),
                    "series_code": codes[sid],
                }
            )
    return pd.DataFrame(rows)
