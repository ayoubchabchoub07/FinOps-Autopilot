"""Forecast and classification metrics with explicit handling of zeros and missing."""

import math


def forecast_metrics(actual, predicted) -> dict:
    """MAE, RMSE, MAPE (actual != 0 only) and WAPE over pairs with a known actual.

    Pairs whose actual is unknown (NaN/None) are excluded and counted, never scored as 0.
    """
    actual, predicted = list(actual), list(predicted)
    pairs = [
        (float(a), float(p))
        for a, p in zip(actual, predicted, strict=True)
        if a is not None and not math.isnan(float(a))
    ]
    excluded = len(actual) - len(pairs)
    if any(math.isnan(p) for _, p in pairs):
        raise ValueError("prediction missing for an observed actual")
    if not pairs:
        return {"n": 0, "excluded_unknown_actual": excluded, "mae": None, "rmse": None,
                "mape": None, "mape_n": 0, "wape": None}  # fmt: skip
    errors = [abs(a - p) for a, p in pairs]
    nonzero = [(a, p) for a, p in pairs if a != 0]
    denominator = sum(abs(a) for a, _ in pairs)
    return {
        "n": len(pairs),
        "excluded_unknown_actual": excluded,
        "mae": sum(errors) / len(pairs),
        "rmse": math.sqrt(sum(e * e for e in errors) / len(pairs)),
        "mape": (sum(abs(a - p) / abs(a) for a, p in nonzero) / len(nonzero)) if nonzero else None,
        "mape_n": len(nonzero),
        "wape": (sum(errors) / denominator) if denominator else None,
    }


def classification_metrics(truth, flagged) -> dict:
    pairs = list(zip(truth, flagged, strict=True))
    tp = sum(1 for t, f in pairs if t and f)
    fp = sum(1 for t, f in pairs if not t and f)
    fn = sum(1 for t, f in pairs if t and not f)
    tn = sum(1 for t, f in pairs if not t and not f)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else (0.0 if tp + fn else None)
    )
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall,
            "f1": f1, "false_positive_rate": fp / (fp + tn) if fp + tn else None}  # fmt: skip
