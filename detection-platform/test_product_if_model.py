"""Controlled vectors exercise model semantics independently of the real batch attestation."""
import json

import numpy as np
import pytest

from product_if_model import QUANTILE, SEED, fit_model, load_model, save_model
from metrics_snapshot import SERVICES


def normal_vectors(rng, count):
    return np.column_stack([rng.normal(3.0, 0.1, count), rng.normal(0.1, 0.01, count),
                            np.zeros(count), rng.normal(0.3, 0.02, count)])


@pytest.fixture(scope="module")
def training():
    rng = np.random.default_rng(2026)
    fit = normal_vectors(rng, 80)
    calibration = normal_vectors(rng, 32)
    return fit_model(fit, calibration), fit, calibration


def test_real_estimator_scores_decrease_on_controlled_outlier_and_calibrated_scores_increase(training):
    model, fit, calibration = training
    sample = [[3.0, 0.1, 0, 0.3], [150.0, 8.0, 0.9, 1.0]]
    raw, calibrated = model.score(sample)
    np.testing.assert_array_equal(raw, model.forest.score_samples(sample))
    assert raw[1] < raw[0]
    assert 0 <= calibrated[0] < calibrated[1] <= 1
    assert model.forest.random_state == SEED == 42
    assert model.forest.max_samples_ == len(fit)
    low, threshold = np.quantile(-model.forest.score_samples(calibration), [0.5, QUANTILE])
    assert model.anchors == {"L": low, "T": threshold, "U": threshold + (threshold - low)}


def test_altering_only_calibration_preserves_the_fitted_forest(training):
    first, fit, calibration = training
    changed = calibration.copy()
    changed[:, 1] *= 1.4
    second = fit_model(fit, changed)
    np.testing.assert_array_equal(first.score(calibration)[0], second.score(calibration)[0])
    assert first.anchors != second.anchors


def test_calibration_is_monotone_bounded_and_preserves_strict_threshold(training):
    model, _, _ = training
    low, threshold, upper = model.low, model.threshold, model.upper
    anomaly = np.array([low - 1, low, (low + threshold) / 2, threshold,
                        np.nextafter(threshold, np.inf), (threshold + upper) / 2, upper, upper + 1])
    scores = model.calibrate(-anomaly)
    assert np.all(np.diff(scores) >= 0)
    assert scores == pytest.approx([0, 0, 0.35, 0.7, 0.7, 0.85, 1, 1])
    assert scores[3] == 0.7 < scores[4]
    assert scores[0] == 0 and scores[-1] == 1


def test_degenerate_calibration_fails_closed(training):
    _, fit, calibration = training
    with pytest.raises(ValueError, match="Degenerate calibration"):
        fit_model(fit, np.repeat(calibration[:1], 10, axis=0))
    with pytest.raises(ValueError, match="two eligible windows"):
        fit_model(fit, [])


@pytest.mark.parametrize("bad", [[[1, 1, 0]], [[1, 1, None, 0]], [[1, 1, 0, np.nan]],
                                 [[np.inf, 1, 0, 0]], [[1, -1, 0, 0]], [[1, 1, 1.01, 0]],
                                 [[1, 1, 0, 101]]])
def test_rejects_incomplete_nonfinite_and_out_of_range_features(training, bad):
    model, _, _ = training
    with pytest.raises(ValueError, match="core4 vectors"):
        model.score(bad)


def test_bundle_round_trip_scores_identical_and_detects_corruption(training, tmp_path):
    model, _, calibration = training
    save_model(model, tmp_path, {"stage": "offline"})
    restored = load_model(tmp_path)
    for before, after in zip(model.score(calibration), restored.score(calibration), strict=True):
        np.testing.assert_array_equal(before, after)
    with pytest.raises(FileExistsError):
        save_model(model, tmp_path, {})
    original = model.score(calibration)[0]
    np.testing.assert_array_equal(original, load_model(tmp_path).score(calibration)[0])
    with (tmp_path / "model.joblib").open("ab") as stream:
        stream.write(b"damaged")
    with pytest.raises(ValueError, match="checksum"):
        load_model(tmp_path)


def test_bundle_rejects_wrong_feature_order_and_changed_calibration(training, tmp_path):
    model, _, _ = training
    save_model(model, tmp_path, {})
    path = tmp_path / "model.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**manifest, "features": list(reversed(manifest["features"]))}),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="contract"):
        load_model(tmp_path)
    manifest["anchors"]["T"] += 0.01
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        load_model(tmp_path)


@pytest.mark.parametrize("service", SERVICES)
def test_service_bundle_cannot_be_loaded_for_another_service(training, tmp_path, service):
    model, _, calibration = training
    save_model(model, tmp_path, {}, service=service)
    restored = load_model(tmp_path, service=service)
    np.testing.assert_array_equal(model.score(calibration)[1], restored.score(calibration)[1])
    other = SERVICES[(SERVICES.index(service) + 1) % len(SERVICES)]
    with pytest.raises(ValueError, match="contract"):
        load_model(tmp_path, service=other)
