"""B06: leakage, chronology, 30-day horizon, metrics, selection, replay and anomalies."""

import csv
import json
from datetime import date, timedelta

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("xgboost")
pytest.importorskip("sklearn")

from ml import anomalies, backtesting, verify_metrics  # noqa: E402
from ml.features import build_matrix, past_features  # noqa: E402
from ml.forecasting import (  # noqa: E402
    BASELINES,
    HORIZON,
    MovingAverage,
    NaiveLast,
    SeasonalNaive,
    XGBoostModel,
)
from ml.metrics import classification_metrics, forecast_metrics  # noqa: E402
from ml.run import _digest, forecast_records  # noqa: E402

START = date(2025, 1, 1)
DAYS = 300
SPIKES = {("acct|svc-a", 230), ("acct|svc-b", 250), ("acct|svc-a", 270), ("acct|svc-b", 285)}


def make_frame(spikes=frozenset(), missing=frozenset()) -> "pd.DataFrame":
    """Two deterministic weekly series with a mild trend; roles 60/20/20 by date."""
    rng = np.random.default_rng(7)
    rows = []
    for sid, base in (("acct|svc-a", 100.0), ("acct|svc-b", 40.0)):
        for index in range(DAYS):
            day = START + timedelta(days=index)
            cost = base * (1 + 0.001 * index) * (0.8 if day.weekday() >= 5 else 1.0)
            cost *= 1 + rng.normal(0, 0.02)
            if (sid, index) in spikes:
                cost *= 2.5
            if (sid, index) in missing:
                cost = np.nan
            role = "train" if index < 180 else "validation" if index < 240 else "test"
            rows.append((sid, "acct", sid.split("|")[1], day, role, cost,
                         "missing" if np.isnan(cost) else "observed"))  # fmt: skip
    return pd.DataFrame(rows, columns=["series_id", "account_id", "service_name", "usage_date",
                                       "role", "cost", "status"])  # fmt: skip


def bounds_of(frame):
    grouped = frame.groupby("role")["usage_date"].agg(["min", "max"])
    return {role: (grouped.loc[role, "min"], grouped.loc[role, "max"]) for role in grouped.index}


def test_features_only_use_strictly_past_values():
    values = np.arange(60, dtype=float)
    reference = past_features(values, 40)
    changed = values.copy()
    changed[40:] = 1e9  # the target day and everything after it
    assert past_features(changed, 40) == reference
    assert reference["lag_1"] == 39 and reference["lag_7"] == 33 and reference["lag_30"] == 10
    assert reference["roll_mean_7"] == pytest.approx(np.mean(values[33:40]))


def test_matrix_row_is_unchanged_by_future_observations():
    frame = make_frame()
    codes = {"acct|svc-a": 0, "acct|svc-b": 1}
    cutoff = START + timedelta(days=200)
    before = build_matrix(frame, codes)
    altered = frame.copy()
    altered.loc[altered["usage_date"] > cutoff, "cost"] = 999999.0
    after = build_matrix(altered, codes)
    mask = before["usage_date"] <= cutoff
    columns = [c for c in before.columns if c != "cost"]
    pd.testing.assert_frame_equal(before.loc[mask, columns], after.loc[mask, columns])


def test_missing_stays_unknown_in_features_not_zero():
    values = np.array([10.0, np.nan, 12.0])
    row = past_features(values, 3)
    assert row["lag_1"] == 12 and row["roll_mean_7"] == pytest.approx(11.0)
    assert np.isnan(past_features(values, 2)["lag_1"])


class Spy:
    """Records what a model is allowed to see."""

    name = "spy"

    def __init__(self):
        self.seen = []

    def forecast(self, history, horizon=HORIZON):
        self.seen.append(history["usage_date"].max())
        return NaiveLast().forecast(history, horizon)


def test_backtest_never_shows_a_model_data_after_its_origin():
    frame = make_frame()
    spy, bounds = Spy(), bounds_of(frame)
    predictions, unavailable = backtesting.backtest(frame, [spy], bounds, "validation")
    origins = backtesting.fold_origins(bounds, "validation")
    assert spy.seen == origins and not unavailable
    assert (predictions["target_date"] > predictions["origin"]).all()
    assert predictions["target_date"].max() <= bounds["validation"][1]
    assert set(predictions["horizon_step"]) == set(range(1, HORIZON + 1))


def test_test_split_folds_start_after_validation():
    bounds = bounds_of(make_frame())
    assert min(backtesting.fold_origins(bounds, "test")) >= bounds["validation"][1]


def test_production_forecast_has_exactly_thirty_dates_per_series_and_ignores_the_future():
    frame = make_frame()
    cutoff = START + timedelta(days=260)
    identity = {"curated_run_id": "a" * 64}
    source = type("S", (), {"data_source": "synthetic", "currency": "USD",
                            "cost_basis": "unblended"})()  # fmt: skip
    args = (cutoff, {}, identity, "b" * 64, "2026-01-01T00:00:00Z", source)
    records = forecast_records(frame, XGBoostModel(), *args)
    per_series = {}
    for record in records:
        per_series.setdefault((record["account_id"], record["service_name"]), set()).add(
            record["target_date"]
        )
    expected = {(cutoff + timedelta(days=i)).isoformat() for i in range(1, 31)}
    assert len(per_series) == 2 and all(dates == expected for dates in per_series.values())
    altered = frame.copy()
    altered.loc[altered["usage_date"] > cutoff, "cost"] = 123456.0
    assert forecast_records(altered, XGBoostModel(), *args) == records


def test_metrics_exclude_unknown_actuals_and_guard_zero_in_mape():
    result = forecast_metrics([10.0, 0.0, float("nan"), 20.0], [12.0, 1.0, 5.0, 16.0])
    assert result["n"] == 3 and result["excluded_unknown_actual"] == 1
    assert result["mae"] == pytest.approx((2 + 1 + 4) / 3)
    assert result["mape_n"] == 2 and result["mape"] == pytest.approx((0.2 + 0.2) / 2)
    assert result["wape"] == pytest.approx(7 / 30)
    assert forecast_metrics([float("nan")], [1.0])["wape"] is None


def test_independent_script_recomputes_archived_metrics(tmp_path):
    frame = make_frame(missing={("acct|svc-a", 200)})
    predictions, _ = backtesting.backtest(frame, [NaiveLast(), SeasonalNaive()], bounds_of(frame),
                                          "validation")  # fmt: skip
    predictions.to_csv(tmp_path / "predictions.csv", index=False, float_format="%.10f")
    scores = backtesting.score(predictions)
    (tmp_path / "metrics.json").write_text(json.dumps({"scores": scores}))
    assert verify_metrics.compare(tmp_path) == []
    rows = list(csv.DictReader((tmp_path / "predictions.csv").open()))
    assert any(row["actual"] == "" for row in rows), "unknown actual must stay empty, not 0"
    scores["baseline_naive_last"]["validation"]["global"]["mae"] += 1
    (tmp_path / "metrics.json").write_text(json.dumps({"scores": scores}))
    assert verify_metrics.compare(tmp_path)


def test_baseline_is_kept_when_no_advanced_model_beats_it():
    def entry(wape):
        return {"validation": {"global": {"wape": wape}}}

    scores = {"baseline_naive_last": entry(0.10), "prophet": entry(0.12), "xgboost": entry(0.10)}
    selection = backtesting.select_model(scores, BASELINES)
    assert selection["selected_model"] == "baseline_naive_last"
    assert selection["advanced_model_beats_baseline"] is False
    scores["xgboost"] = entry(0.05)
    better = backtesting.select_model(scores, BASELINES)
    assert better["selected_model"] == "xgboost" and better["advanced_model_beats_baseline"]


def test_same_seed_and_data_reproduce_identical_predictions():
    frame = make_frame()
    history = frame[frame["usage_date"] <= START + timedelta(days=239)]
    first = XGBoostModel(seed=42).forecast(history)
    second = XGBoostModel(seed=42).forecast(history)
    pd.testing.assert_frame_equal(first, second)
    assert _digest({"a": 1, "b": 2}) == _digest({"b": 2, "a": 1})


def test_baselines_skip_unknown_values():
    frame = make_frame(missing={("acct|svc-a", 239), ("acct|svc-a", 232)})
    history = frame[frame["usage_date"] <= START + timedelta(days=239)]
    for model in (NaiveLast(), SeasonalNaive(), MovingAverage()):
        predicted = model.forecast(history)
        assert not predicted["predicted"].isna().any(), model.name


def labels_for(frame, spikes):
    index = {(sid, START + timedelta(days=i)) for sid, i in spikes}
    return pd.DataFrame(
        [(r.series_id, r.usage_date, "spike" if (r.series_id, r.usage_date) in index else "normal",
          (r.series_id, r.usage_date) in index) for r in frame.itertuples()],
        columns=["series_id", "usage_date", "event_type", "is_anomaly"])  # fmt: skip


@pytest.mark.parametrize("detector", ["residual_scores", "isolation_forest_scores"])
def test_detectors_are_calibrated_on_validation_and_scored_on_separate_test(detector):
    spikes = SPIKES | {("acct|svc-a", 190), ("acct|svc-b", 205), ("acct|svc-a", 220)}
    frame = make_frame(spikes=spikes)
    labels = labels_for(frame, spikes)
    scored = getattr(anomalies, detector)(frame)
    calibration = anomalies.calibrate(scored, labels)
    assert calibration["calibrated_on"] == "validation"
    result = anomalies.evaluate(scored, labels, calibration["threshold"], "test")
    assert result["labelled_anomalies"] == 3  # spikes at 250, 270, 285 fall in test
    assert result["recall"] >= 2 / 3 and result["precision"] is not None
    # Changing test labels must not move the threshold (no tuning on test).
    flipped = labels.copy()
    flipped.loc[flipped["usage_date"] >= START + timedelta(days=240), "is_anomaly"] = False
    assert anomalies.calibrate(scored, flipped)["threshold"] == calibration["threshold"]


def test_unknown_cost_days_are_not_scored_as_anomalies():
    frame = make_frame(spikes=SPIKES, missing={("acct|svc-a", 260)})
    scored = anomalies.residual_scores(frame)
    row = scored[(scored["series_id"] == "acct|svc-a")
                 & (scored["usage_date"] == START + timedelta(days=260))]  # fmt: skip
    assert row["score"].isna().all()


def test_classification_metrics_counts():
    result = classification_metrics([True, True, False, False], [True, False, True, False])
    assert (result["tp"], result["fp"], result["fn"], result["tn"]) == (1, 1, 1, 1)
    assert result["precision"] == 0.5 and result["recall"] == 0.5 and result["f1"] == 0.5
    assert classification_metrics([False], [False])["f1"] is None


def test_sagemaker_entry_point_maps_container_paths_to_the_shared_run(tmp_path, monkeypatch):
    import json

    from ml.training import train

    seen = {}

    def fake_run(curated_root, curated_run_id, labels_root, output, cutoff=None, seed=42):
        seen.update(curated=curated_root, run=curated_run_id, labels=labels_root, output=output,
                    cutoff=cutoff, seed=seed)  # fmt: skip
        return {"run_id": "r", "replay": "CREATED", "label": "SYNTHETIC/DEMO", "selection": {},
                "forecast": {}, "interval_coverage": {}}  # fmt: skip

    monkeypatch.setattr("ml.run.run", fake_run)
    config = tmp_path / "input/config"
    config.mkdir(parents=True)
    (config / "hyperparameters.json").write_text(
        json.dumps({"curated_run_id": "abc", "cutoff": "2025-12-10", "seed": "7"}))  # fmt: skip
    assert train.main({"SM_BASE_DIR": str(tmp_path)}) == 0
    assert seen == {"curated": tmp_path / "input/data/curated", "run": "abc",
                    "labels": tmp_path / "input/data/labels", "output": tmp_path / "model",
                    "cutoff": date(2025, 12, 10), "seed": 7}  # fmt: skip
    (config / "hyperparameters.json").write_text("{}")
    assert train.main({"SM_BASE_DIR": str(tmp_path)}) == 1
    assert "KeyError" in (tmp_path / "output/failure").read_text()
