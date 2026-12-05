"""Exercise the offline entry point against the pinned local Product captures."""
import gzip
import hashlib
import json

import numpy as np
import pytest

from feature_batch import SAMPLES
from product_if_data import PRODUCT, ROLES
from product_if_model import QUANTILE, load_model
from product_if_train import DEFAULT_PLAN, DEFAULT_SAMPLES, train
from feature_capture import utc


def test_real_split_artifact_and_both_holdouts(tmp_path):
    output = tmp_path / "product"
    train(DEFAULT_PLAN, DEFAULT_SAMPLES, output)
    report = json.loads((output / "report.json").read_bytes())
    document = json.loads((output / "model.json").read_bytes())
    restored = load_model(output)
    assert report["modelSha256"] == hashlib.sha256((output / "model.joblib").read_bytes()).hexdigest()
    assert report["splitPlanSha256"] == hashlib.sha256((output / "split-plan.json").read_bytes()).hexdigest()
    assert document["features"] == ["request_rate", "p95_latency_seconds", "error_rate", "cpu_usage"]
    assert document["metadata"]["service"] == PRODUCT
    assert document["metadata"]["updateAsOfUtc"] is None
    assert document["metadata"]["trainingDataEndUtc"] == max(
        row["endUtc"] for row in report["windows"] if row["selected"] and row["role"] == "fit")

    # Independently compare every admitted vector with the original archived measurements.
    observed = {}
    for run in report["batches"]:
        with gzip.open(DEFAULT_SAMPLES / run / SAMPLES, "rt", encoding="utf-8") as stream:
            for window in map(json.loads, stream):
                if window["service.name"] == PRODUCT:
                    observed[run, window["queryUtc"]] = window
    for row in report["windows"]:
        if row["selected"]:
            source = observed[row["runId"], row["queryUtc"]]
            assert source["normal_eligible"]
            assert row["vector"] == [source["features"][k]["value"] for k in document["features"]]
        else:
            assert row["reasons"] and "vector" not in row

    for role in ROLES:
        rows = [r for r in report["windows"] if r["role"] == role and r["selected"]]
        assert len(rows) == report["roles"][role]["selected"] > 0
        if role == "calibration":
            anomaly = -restored.forest.score_samples([r["vector"] for r in rows])
            np.testing.assert_array_equal([restored.low, restored.threshold], np.quantile(anomaly, [0.5, QUANTILE]))
        if role in ("release_validation", "test"):
            vectors = [r["vector"] for r in rows]
            raw, calibrated = restored.score(vectors)
            np.testing.assert_array_equal(raw, [r["scoreSamples"] for r in rows])
            np.testing.assert_array_equal(raw, restored.forest.score_samples(vectors))
            np.testing.assert_array_equal(calibrated, [r["calibratedScore"] for r in rows])
            assert report["roles"][role]["scores"]["reloadIdentical"]
    assert min(256, report["roles"]["fit"]["selected"]) == restored.forest.max_samples_
    assert report["roles"]["excluded"]["selected"] == 0
    with pytest.raises(FileExistsError):
        train(DEFAULT_PLAN, DEFAULT_SAMPLES, output)


def test_non_product_daily_training_writes_matching_bundle_and_actual_fit_end(tmp_path, monkeypatch):
    import product_if_train
    from test_product_if_model import normal_vectors

    rng = np.random.default_rng(20261206)
    start = 1_798_900_000
    as_of = utc(start + 40000)
    selected, roles, windows = {}, {}, []
    for index, role in enumerate(ROLES):
        matrix = normal_vectors(rng, 80 if role == "fit" else 32)
        selected[role] = [{"runId": "controlled-unit-fixture", "startUtc": utc(start + index * 10000 + n * 120),
                           "endUtc": utc(start + index * 10000 + (n + 1) * 120), "load": "normal",
                           "vector": vector.tolist()} for n, vector in enumerate(matrix)]
        roles[role] = {"selected": len(matrix), "nonOverlappingBlocks": len(matrix)}
        windows.extend({**row, "role": role, "selected": True} for row in selected[role])
    selected["fit"].reverse()
    audit = {"updateAsOfUtc": as_of, "roles": roles, "windows": windows}
    observed = []

    def prepare(*args, service):
        observed.append(service)
        return selected, audit

    monkeypatch.setattr(product_if_train, "prepare_splits", prepare)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"updateAsOfUtc": as_of}), encoding="utf-8")
    output = tmp_path / "payment"
    report = train(plan, tmp_path, output, service="payment-service")
    document = json.loads((output / "model.json").read_bytes())
    assert observed == ["payment-service"]
    assert document["service"] == document["metadata"]["service"] == "payment-service"
    assert document["metadata"]["usage"] == "daily_candidate"
    assert document["metadata"]["updateAsOfUtc"] == as_of
    assert document["metadata"]["trainingDataEndUtc"] == utc(start + 80 * 120)
    assert report["roles"]["release_validation"]["scores"]["reloadIdentical"]
    restored = load_model(output, service="payment-service")
    raw, calibrated = restored.score([r["vector"] for r in selected["test"]])
    rows = [r for r in report["windows"] if r["role"] == "test"]
    np.testing.assert_array_equal(raw, [r["scoreSamples"] for r in rows])
    np.testing.assert_array_equal(calibrated, [r["calibratedScore"] for r in rows])
