"""Controlled complete bundles test publication mechanics, not field performance."""
import hashlib
import json

import numpy as np
import pytest

import if_registry
from feature_capture import unix, utc
from feature_window import CORE_FIELDS
from if_registry import Registry
from product_if_model import fit_model, save_model


NOW = unix("2026-12-06T14:00:00Z")
SERVICE = "product-service"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def vectors():
    rng = np.random.default_rng(42)
    def normal(count):
        return np.column_stack([rng.normal(2, 0.1, count), rng.normal(0.1, 0.01, count),
                                np.zeros(count), rng.normal(0.3, 0.02, count)])
    fit, calibration = normal(256), normal(100)
    return fit_model(fit, calibration), fit, calibration


def candidate(directory, vectors, *, service=SERVICE, validation_bad=False, fit_count=256, tag="first",
              qualification=None):
    directory.mkdir()
    model, fit, calibration = vectors
    rows = []
    t = NOW - 16 * 3600
    for role, matrix in (("fit", fit[:fit_count]), ("calibration", calibration),
                         ("release_validation", calibration)):
        for index, vector in enumerate(matrix):
            value = [150, 8, 0.9, 1] if validation_bad and role == "release_validation" else vector.tolist()
            rows.append({"runId": "controlled-test-" + tag, "startUtc": utc(t), "endUtc": utc(t + 120),
                         "load": ("low", "medium", "high")[index % 3], "role": role, "selected": True,
                         "reasons": [], "vector": value})
            t += 120
    plan = {"schemaVersion": 1, "updateAsOfUtc": utc(NOW), "batches": [], "testOnly": True}
    if qualification is not None:
        plan["qualification"] = qualification
    write_json(directory / "split-plan.json", plan)
    plan_hash = hashlib.sha256((directory / "split-plan.json").read_bytes()).hexdigest()
    save_model(model, directory, {"usage": "daily_candidate", "service": service, "updateAsOfUtc": utc(NOW),
               "trainingDataEndUtc": max(r["endUtc"] for r in rows if r["role"] == "fit"),
               "splitPlanSha256": plan_hash, "testOnly": True}, service=service)
    manifest = json.loads((directory / "model.json").read_bytes())
    write_json(directory / "report.json", {"windows": rows, "splitPlanSha256": plan_hash,
                                           "modelSha256": manifest["sha256"]["model.joblib"]})
    return directory


def activate(registry, path):
    version = registry.stage(SERVICE, path, NOW)["version"]
    assert registry.shadow(SERVICE, version, NOW)["candidate"]["passed"]
    assert registry.promote(SERVICE, version, NOW)["status"] == "PROMOTED"
    return version


def feature_row(at=NOW):
    return {"service.name": SERVICE, "queryUtc": utc(at), "feature_version": "if_core4_v1",
            "valid_core4": True, "features": {
                name: {"value": value, "is_missing": False, "source_time": at - 5}
                for name, value in zip(CORE_FIELDS, [2, 0.1, 0, 0.3], strict=True)}}


def test_publish_shadow_comparison_reject_and_rollback_preserve_service_isolation(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    assert registry.status(SERVICE, NOW)["state"] == "UNTRAINED"
    first = activate(registry, candidate(tmp_path / "first", vectors))
    pointer = (tmp_path / "registry" / SERVICE / "active.json").read_bytes()
    assert registry.promote(SERVICE, first, NOW + 1)["status"] == "PROMOTED"
    assert (tmp_path / "registry" / SERVICE / "active.json").read_bytes() == pointer
    second_path = candidate(tmp_path / "second", vectors, tag="second")
    second = registry.stage(SERVICE, second_path, NOW)["version"]
    shadow = registry.shadow(SERVICE, second, NOW)
    assert shadow["baseline"]["version"] == first
    assert shadow["baseline"]["scores"] == [row["score"] for row in shadow["candidate"]["scores"]]
    assert shadow["emitsAlerts"] is False
    assert registry.promote(SERVICE, second, NOW)["status"] == "PROMOTED"
    bad = registry.stage(SERVICE, candidate(tmp_path / "bad", vectors, validation_bad=True), NOW)["version"]
    assert not registry.shadow(SERVICE, bad, NOW)["candidate"]["passed"]
    assert registry.promote(SERVICE, bad, NOW)["status"] == "REJECTED"
    assert registry.status(SERVICE, NOW)["version"] == second
    assert registry.rollback(SERVICE, NOW)["version"] == first
    assert registry.status("payment-service", NOW)["state"] == "UNTRAINED"


@pytest.mark.parametrize("kind", ["fit_count", "loads", "overlap", "day", "tampered_shadow", "missing_shadow"])
def test_publication_fails_closed_for_insufficient_or_invalid_evidence(tmp_path, vectors, kind):
    registry = Registry(tmp_path / "registry", tmp_path)
    path = candidate(tmp_path / "candidate", vectors, fit_count=255 if kind == "fit_count" else 256)
    report_path = path / "report.json"
    report = json.loads(report_path.read_bytes())
    if kind == "loads":
        for row in report["windows"]:
            row["load"] = "low"
    if kind == "overlap":
        row = next(r for r in report["windows"] if r["role"] == "calibration")
        row.update(startUtc=report["windows"][0]["startUtc"], endUtc=report["windows"][0]["endUtc"])
    if kind == "day":
        report["windows"][-1].update(startUtc=utc(NOW - 120), endUtc=utc(NOW))
    write_json(report_path, report)
    version = registry.stage(SERVICE, path, NOW)["version"]
    if kind != "missing_shadow":
        registry.shadow(SERVICE, version, NOW)
    if kind == "tampered_shadow":
        path = tmp_path / "registry" / SERVICE / "shadows" / f"{version}.json"
        saved = json.loads(path.read_bytes())
        saved["candidate"]["validationExceedance"] = 0.0
        write_json(path, saved)
    result = registry.promote(SERVICE, version, NOW)
    assert result["status"] == "REJECTED"
    assert registry.status(SERVICE, NOW)["state"] == "UNTRAINED"


def test_final_test_rows_are_not_used_to_select_or_reject_a_release(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    path = candidate(tmp_path / "candidate", vectors)
    report_path = path / "report.json"
    report = json.loads(report_path.read_bytes())
    report["windows"].append({"role": "test", "selected": True, "vector": [999, 999, 1, 1]})
    write_json(report_path, report)
    activate(registry, path)


def test_smoke_only_candidate_cannot_publish_even_with_complete_sample_counts(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    previous = activate(registry, candidate(tmp_path / "first", vectors))
    smoke = candidate(tmp_path / "smoke", vectors, qualification="smoke-only", tag="smoke")
    version = registry.stage(SERVICE, smoke, NOW)["version"]
    report = registry.shadow(SERVICE, version, NOW)
    assert report["candidate"]["blocks"] == {"fit": 256, "calibration": 100, "release_validation": 100}
    assert report["candidate"]["reasons"] == ["SMOKE_ONLY_CAPTURE"]
    assert registry.promote(SERVICE, version, NOW)["status"] == "REJECTED"
    assert registry.status(SERVICE, NOW)["version"] == previous


def test_damaged_and_cross_service_bundles_cannot_replace_active_model(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    path = candidate(tmp_path / "candidate", vectors)
    first = activate(registry, path)
    with pytest.raises(ValueError, match="agree"):
        registry.stage("payment-service", path, NOW)
    with (tmp_path / "registry" / SERVICE / "versions" / first / "model.joblib").open("ab") as stream:
        stream.write(b"damaged")
    assert registry.status(SERVICE, NOW)["state"] == "FAILED"
    assert registry.score(feature_row(), NOW)["score"] is None
    assert registry.status(SERVICE, NOW)["mode"] == "rules_only"


def test_expiration_and_rollback_do_not_extend_model_age(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    activate(registry, candidate(tmp_path / "first", vectors))
    activate(registry, candidate(tmp_path / "second", vectors, tag="second"))
    future = NOW + 49 * 3600
    assert registry.status(SERVICE, future)["state"] == "STALE"
    assert registry.rollback(SERVICE, future)["status"] == "REJECTED"
    assert registry.score(feature_row(future), future)["score"] is None


def test_pointer_write_failure_preserves_previous_active_bundle(tmp_path, vectors, monkeypatch):
    registry = Registry(tmp_path / "registry", tmp_path)
    first = activate(registry, candidate(tmp_path / "first", vectors))
    second = registry.stage(SERVICE, candidate(tmp_path / "second", vectors, tag="second"), NOW)["version"]
    registry.shadow(SERVICE, second, NOW)
    def fail(*args):
        raise OSError("controlled atomic replace failure")
    monkeypatch.setattr(if_registry.os, "replace", fail)
    with pytest.raises(OSError, match="controlled"):
        registry.promote(SERVICE, second, NOW)
    assert registry.status(SERVICE, NOW)["version"] == first


def test_changed_baseline_requires_a_new_shadow_comparison(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    first_path = candidate(tmp_path / "first", vectors)
    second = registry.stage(SERVICE, candidate(tmp_path / "second", vectors, tag="second"), NOW)["version"]
    registry.shadow(SERVICE, second, NOW)
    activate(registry, first_path)
    assert registry.promote(SERVICE, second, NOW)["status"] == "REJECTED"
    registry.shadow(SERVICE, second, NOW)
    assert registry.promote(SERVICE, second, NOW)["status"] == "PROMOTED"


def test_score_rejects_bad_source_time_and_preserves_no_fit_boundary(tmp_path, vectors, monkeypatch):
    registry = Registry(tmp_path / "registry", tmp_path)
    version = activate(registry, candidate(tmp_path / "first", vectors))
    def no_training(*args, **kwargs):
        raise AssertionError("Online scoring cannot fit")
    monkeypatch.setattr(type(vectors[0].forest), "fit", no_training)
    row = feature_row()
    assert registry.score(row, NOW)["score"] is not None
    assert registry.score(row, NOW, shadow_version=version)["mode"] == "shadow"
    assert registry.score(row, NOW + 46)["reason"] == "CAPTURE_STALE_OR_IN_FUTURE"
    row["features"]["cpu_usage"]["source_time"] = NOW - 46
    assert registry.score(row, NOW)["score"] is None


def test_score_source_age_is_bounded_against_actual_prediction_time(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    version = activate(registry, candidate(tmp_path / "candidate", vectors))
    # Each separate lag is under 45s, but the raw observations are already 80s old.
    row = feature_row(NOW)
    for field in row["features"].values():
        field["source_time"] = NOW - 40
    assert registry.score(row, NOW)["score"] is not None  # Explicit capture-clock replay.
    for shadow in (None, version):
        result = registry.score(row, NOW + 40, shadow_version=shadow)
        assert result["score"] is None
        assert result["reason"] == "CORE_SOURCE_MISSING_OR_STALE"


def test_trusted_path_and_writer_lock_are_enforced(tmp_path, vectors):
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    registry = Registry(trusted / "registry", trusted)
    with pytest.raises(ValueError, match="trusted"):
        registry.stage(SERVICE, candidate(tmp_path / "outside", vectors), NOW)
    directory = registry._service(SERVICE)
    directory.mkdir(parents=True)
    (directory / ".writer.lock").write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="REGISTRY_BUSY"):
        registry.shadow(SERVICE, "a" * 64, NOW)


def test_offline_prototype_cannot_be_staged_as_daily_candidate(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    path = candidate(tmp_path / "candidate", vectors)
    manifest_path = path / "model.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["metadata"]["usage"] = "offline_prototype"
    write_json(manifest_path, manifest)
    with pytest.raises(ValueError, match="agree"):
        registry.stage(SERVICE, path, NOW)
