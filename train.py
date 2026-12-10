"""Train, select on a pre-test period, evaluate, and export a verified model."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error

from service.model import DEFAULTS, evaluate, features, residual_inputs

ROOT = Path(__file__).resolve().parent
VALIDATION_START = "2017-07-01"
TEST_START = "2018-07-01"
REPLAY_START = "2018-08-15"
INPUTS = ["date", "hour", "temp_c", *DEFAULTS]


def prepare(path):
    raw = pd.read_csv(path, keep_default_na=False, parse_dates=["date_time"])
    target = raw["traffic_volume"]
    if (~np.isfinite(target) | (target < 0) | (target % 1 != 0)).any():
        raise ValueError("Traffic counts must be finite nonnegative integers.")
    if not raw.date_time.dt.floor("h").equals(raw.date_time):
        raise ValueError("Expected hour-aligned timestamps.")
    holidays = raw.loc[raw.holiday.ne("None")].assign(day=lambda x: x.date_time.dt.date)
    if holidays.groupby("day").holiday.nunique().gt(1).any():
        raise ValueError("Conflicting holiday names for the same day.")
    holiday_map = holidays.drop_duplicates("day").set_index("day").holiday
    # Duplicate weather readings for an hour normally share one label. Audit conflicts
    # and represent them by the median of the distinct reported counts.
    grouped = raw.groupby("date_time").traffic_volume
    conflicts = int(grouped.nunique().gt(1).sum())
    counts = raw[["date_time", "traffic_volume"]].drop_duplicates().groupby("date_time").traffic_volume.median()
    data = raw.drop_duplicates("date_time").sort_values("date_time").copy()
    data["traffic_volume"] = data.date_time.map(counts)
    data["date"] = data.date_time.dt.strftime("%Y-%m-%d")
    data["hour"] = data.date_time.dt.hour
    data["holiday"] = data.date_time.dt.date.map(holiday_map).fillna("None")
    data["temp_c"] = data.temp - 273.15
    valid = (
        data.temp_c.between(-80, 65) & data.rain_1h.between(0, 300)
        & data.snow_1h.between(0, 300) & data.clouds_all.between(0, 100)
    )
    audit = dict(
        raw_rows=len(raw), exact_duplicates=int(raw.duplicated().sum()),
        duplicate_timestamps=len(raw) - len(data), conflicting_target_hours=conflicts,
        missing_hours=int((data.date_time.max() - data.date_time.min()).total_seconds() / 3600) + 1 - len(data),
        invalid_weather_hours=int((~valid).sum()),
    )
    return data.loc[valid].reset_index(drop=True), audit


def scores(y, predicted):
    return dict(n=len(y), mae=mean_absolute_error(y, predicted),
                rmse=root_mean_squared_error(y, predicted), r2=r2_score(y, predicted))


def profile_fit(frame):
    return frame.assign(dow=frame.date_time.dt.dayofweek).groupby(["dow", "hour"]).traffic_volume.mean()


def profile_predict(profile, frame):
    keys = pd.MultiIndex.from_arrays([frame.date_time.dt.dayofweek, frame.hour])
    return profile.reindex(keys).fillna(profile.mean()).to_numpy()


def fit_seasonal_profile(frame):
    """Smooth normal hourly medians across adjacent months, excluding labelled holidays."""
    regular = frame.loc[frame.holiday.eq("None")].copy()
    buckets = regular.groupby([regular.date_time.dt.dayofweek, regular.hour])
    if regular.empty:
        raise ValueError("Seasonal medians need non-holiday training examples.")
    fallback = float(regular.traffic_volume.median())
    table = np.full((12, 7, 24), fallback)
    for (dow, hour), group in buckets:
        months = group.date_time.dt.month.to_numpy()
        y = group.traffic_volume.to_numpy()
        for month in range(1, 13):
            distance = abs(months - month)
            nearby = np.minimum(distance, 12 - distance) <= 1
            table[month - 1, dow, hour] = np.median(y[nearby]) if nearby.sum() >= 8 else np.median(y)
    return table.tolist()


def residual_matrix(profile, rows):
    offsets, inputs = zip(*(residual_inputs(profile, row) for row in rows))
    return np.asarray(offsets), np.asarray(inputs, dtype=np.float32)


def candidates():
    return {
        "linear": (LinearRegression(), False),
        "forest": (RandomForestRegressor(n_estimators=150, max_depth=12, min_samples_leaf=15,
                                         max_features="sqrt", n_jobs=4, random_state=42), False),
        "notebook_boosting": (GradientBoostingRegressor(n_estimators=200, max_depth=5,
                              min_samples_leaf=15, subsample=.8, random_state=42), False),
        "calendar_boosting": (GradientBoostingRegressor(n_estimators=260, max_depth=6,
                              min_samples_leaf=25, subsample=.85, learning_rate=.07,
                              random_state=42), True),
        "robust_calendar_boosting": (GradientBoostingRegressor(n_estimators=250, max_depth=6,
                                    min_samples_leaf=25, subsample=.85, learning_rate=.07,
                                    loss="huber", random_state=42), True),
    }


def export(model, enriched):
    trees = []
    for estimator in model.estimators_.flat:
        tree = estimator.tree_
        nodes = []
        for i in range(tree.node_count):
            if tree.feature[i] < 0:
                nodes.append([-1, float(tree.value[i, 0, 0])])
            else:
                nodes.append([int(tree.feature[i]), float(tree.threshold[i]),
                              int(tree.children_left[i]), int(tree.children_right[i])])
        trees.append(nodes)
    return dict(enriched=enriched, intercept=float(model.init_.constant_[0, 0]),
                weight=model.learning_rate, trees=trees)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    data, audit = prepare(args.csv)
    rows = data[INPUTS].to_dict("records")
    matrices = {mode: np.asarray([features(row, mode) for row in rows], dtype=np.float32)
                for mode in (False, True)}
    target = data.traffic_volume.to_numpy()
    initial = data.date.lt(VALIDATION_START).to_numpy()
    pretest = data.date.lt(TEST_START).to_numpy()
    validation = pretest & ~initial
    replay = data.date.ge(REPLAY_START).to_numpy()
    test = ~pretest & ~replay
    if min(map(np.count_nonzero, (initial, validation, test, replay))) < 2:
        raise ValueError("CSV must cover all four chronological periods.")
    validation_scores = {
        "hour_weekday": scores(target[validation], profile_predict(profile_fit(data[initial]), data[validation]))
    }
    models = candidates()
    for name, (model, enriched) in models.items():
        x = matrices[enriched]
        print(f"Validating {name}", flush=True)
        model.fit(x[initial], target[initial])
        validation_scores[name] = scores(target[validation], np.maximum(0, np.rint(model.predict(x[validation]))))
    # Fit seasonal medians strictly inside the fitting subset. Use the same table
    # to compute both training residuals and held-out predictions.
    initial_profile = fit_seasonal_profile(data[initial])
    offsets, residual_x = residual_matrix(initial_profile, rows)
    residual_models = {
        name: GradientBoostingRegressor(n_estimators=trees, max_depth=depth, min_samples_leaf=leaf,
                                        subsample=.85, learning_rate=.05, loss="huber", random_state=42)
        for name, depth, trees, leaf in (("seasonal_residual", 4, 180, 32),
                                         ("seasonal_residual_fine", 5, 250, 30))
    }
    for name, candidate in residual_models.items():
        candidate.fit(residual_x[initial], target[initial] - offsets[initial])
        predicted = offsets[validation] + candidate.predict(residual_x[validation])
        validation_scores[name] = scores(target[validation], np.maximum(0, np.rint(predicted)))
        models[name] = candidate, True

    # Promotable models use the same dependency-free tree export contract.
    selected = min((name for name, (model, _) in models.items()
                    if isinstance(model, GradientBoostingRegressor)),
                   key=lambda name: validation_scores[name]["mae"])
    print(f"Selected {selected}", flush=True)
    model, enriched = models[selected]
    x = matrices[enriched]
    offsets = np.zeros(len(rows))
    if selected in residual_models:
        final_profile = fit_seasonal_profile(data[pretest])
        offsets, x = residual_matrix(final_profile, rows)
    model.fit(x[pretest], target[pretest] - offsets[pretest])
    artifact = export(model, enriched)
    if selected in residual_models:
        artifact["seasonal_profile"] = final_profile
    canonical = json.dumps(artifact, separators=(",", ":"), allow_nan=False).encode()
    artifact["version"] = selected + "-" + hashlib.sha256(canonical).hexdigest()[:12]
    binary = gzip.compress(json.dumps(artifact, separators=(",", ":")).encode(), mtime=0)
    loaded = json.loads(gzip.decompress(binary))
    later = np.flatnonzero(~pretest)
    served = np.array([evaluate(loaded, rows[i]) for i in later])
    np.testing.assert_array_equal(served, np.maximum(0, np.rint(offsets[later] + model.predict(x[later]))))
    # Evaluate the reconstructed notebook model after the champion is frozen.
    reference, reference_mode = models["notebook_boosting"]
    reference_x = matrices[reference_mode]
    if selected != "notebook_boosting":
        reference.fit(reference_x[pretest], target[pretest])
    reference_predictions = np.maximum(0, np.rint(reference.predict(reference_x)))
    prior_model, _ = models["robust_calendar_boosting"]
    if selected != "robust_calendar_boosting":
        prior_model.fit(matrices[True][pretest], target[pretest])
    prior_predictions = np.maximum(0, np.rint(prior_model.predict(matrices[True])))
    by_row = np.full(len(data), np.nan)
    by_row[later] = served
    profile = profile_fit(data[pretest])
    report = dict(model_version=artifact["version"], dataset_sha256=hashlib.sha256(args.csv.read_bytes()).hexdigest(),
                  audit=audit, split_counts=dict(fit=int(initial.sum()), validation=int(validation.sum()),
                  test=int(test.sum()), replay=int(replay.sum())), validation=validation_scores,
                  parity_rows=len(later), model_bytes=len(binary))
    for label, mask in (("test", test), ("replay", replay)):
        period = data[mask]
        predictions = by_row[mask]
        baseline = profile_predict(profile, period)
        results = dict(hour_weekday=scores(target[mask], baseline), selected=scores(target[mask], predictions))
        results["prior_release"] = scores(target[mask], prior_predictions[mask])
        results["notebook_boosting"] = scores(target[mask], reference_predictions[mask])
        results["mae_improvement_vs_notebook_pct"] = 100 * (
            1 - results["selected"]["mae"] / results["notebook_boosting"]["mae"]
        )
        results["mae_improvement_pct"] = 100 * (1 - results["selected"]["mae"] / results["hour_weekday"]["mae"])
        busy = period.date_time.dt.dayofweek.lt(5) & period.hour.isin([7, 8, 16, 17])
        for key, subset in dict(rush=busy, overnight=period.hour.lt(5), holiday=period.holiday.ne("None")).items():
            keep = subset.to_numpy()
            if keep.sum() >= 2:
                results[key] = dict(selected=scores(target[mask][keep], predictions[keep]),
                                    hour_weekday=scores(target[mask][keep], baseline[keep]))
        report[label] = results
    (ROOT / "service/model.json.gz").write_bytes(binary)
    (ROOT / "metrics.json").write_text(json.dumps(report, indent=2) + "\n")
    data.loc[replay, [*INPUTS, "traffic_volume"]].assign(prediction=by_row[replay].astype(int)).to_csv(
        ROOT / "historical_replay.csv", index=False
    )
    print(json.dumps({key: report[key] for key in ("model_version", "test", "replay")}, indent=2))


if __name__ == "__main__":
    main()
