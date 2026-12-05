"""Daily six-service orchestration retains publication gates and service isolation."""
import json

import pytest

import six_service_update as update
from feature_capture import utc
from metrics_snapshot import SERVICES
from product_if_data import ROLES
from test_feature_batch import RUN, T, load
from test_product_if_data import capture, write_plan


def daily_capture(tmp_path):
    path, plan = capture(tmp_path)
    plan["updateAsOfUtc"] = utc(T + 1000)
    return write_plan(path, plan)


def test_real_six_service_audit_keeps_low_traffic_service_and_all_block_gaps(tmp_path):
    plan = daily_capture(tmp_path)
    result = update.run_update(plan, tmp_path, tmp_path / "check", check_only=True)
    assert set(result["services"]) == set(SERVICES)
    assert not result["publicationPerformed"]
    for service, report in result["services"].items():
        assert report["status"] == "BLOCKED" and report["candidate"] is None
        assert report["missingBlocks"]["fit"] > 0
        assert report["missingBlocks"]["calibration"] > 0
        assert report["missingBlocks"]["release_validation"] > 0
        assert (tmp_path / "check" / service / "coverage.json").exists()
    payment = result["services"]["payment-service"]
    assert payment["missingBlocks"] == {"fit": 256, "calibration": 100, "release_validation": 100}
    assert "INSUFFICIENT_TEST_WINDOWS" in payment["trainingBlockers"]
    assert update.run_update(plan, {RUN: tmp_path / RUN}, tmp_path / "check", check_only=True) == result


@pytest.mark.parametrize("short_role", ("fit", "calibration", "release_validation", "test", None))
def test_no_training_below_any_strict_gate(tmp_path, monkeypatch, short_role):
    plan = daily_capture(tmp_path)
    calls = []

    def prepare(*args, **kwargs):
        roles = {role: {"selected": 1000, "nonOverlappingBlocks": minimum}
                 for role, minimum in {**update.MINIMUM_BLOCKS, "test": 1}.items()}
        if short_role == "test":
            roles["test"]["selected"] = 0
        elif short_role:
            roles[short_role]["nonOverlappingBlocks"] -= 1
        return {}, {"roles": roles}

    def train(plan_path, archives, candidate, *, service):
        calls.append(service)
        candidate.mkdir()

    monkeypatch.setattr(update, "prepare_splits", prepare)
    monkeypatch.setattr(update, "train", train)
    result = update.run_update(plan, tmp_path, tmp_path / "update")
    assert calls == (list(SERVICES) if short_role is None else [])
    assert all(r["status"] == ("OFFLINE_CANDIDATE" if short_role is None else "BLOCKED")
               for r in result["services"].values())


def test_one_service_failure_does_not_hide_other_service_coverage(tmp_path, monkeypatch):
    plan = daily_capture(tmp_path)
    original = update.prepare_splits

    def prepare(*args, service, **kwargs):
        if service == "inventory-service":
            raise ValueError("controlled service-specific evidence failure")
        return original(*args, service=service, **kwargs)

    monkeypatch.setattr(update, "prepare_splits", prepare)
    result = update.run_update(plan, tmp_path, tmp_path / "update", check_only=True)
    assert result["services"]["inventory-service"]["status"] == "FAILED"
    assert all(item["status"] == "BLOCKED" for service, item in result["services"].items()
               if service != "inventory-service")


def test_cutoff_required_pinned_and_cannot_be_changed_in_workspace(tmp_path):
    path, _ = capture(tmp_path)
    with pytest.raises(ValueError, match="requires updateAsOfUtc"):
        update.run_update(path, tmp_path, tmp_path / "absent")
    workspace = tmp_path / "pinned"
    update.run_update(path, tmp_path, workspace, as_of=utc(T + 1000), check_only=True)
    with pytest.raises(ValueError, match="Different update-plan"):
        update.run_update(path, tmp_path, workspace, as_of=utc(T + 1100), check_only=True)
    frozen = workspace / update.PLAN
    with pytest.raises(ValueError, match="differs from the frozen"):
        update.run_update(frozen, tmp_path, tmp_path / "different", as_of=utc(T + 1200))


def test_expired_data_is_not_rescued_by_other_services_or_history(tmp_path):
    path, _ = capture(tmp_path)
    result = update.run_update(path, tmp_path, tmp_path / "old", as_of=utc(T + 2 * 86400), check_only=True)
    assert all(r["missingBlocks"] == update.MINIMUM_BLOCKS for r in result["services"].values())
    assert all(r["status"] == "BLOCKED" for r in result["services"].values())


def protocol_capture(tmp_path):
    def annotation(batch):
        limits = [-240, 180, 360, 540, 740]
        batch["protocolSha256"] = "a" * 64
        batch["loads"] = [{**load("normal", limits[index], limits[index + 1]), "role": role}
                          for index, role in enumerate(ROLES)]

    path, plan = capture(tmp_path, annotation=annotation)
    plan["updateAsOfUtc"] = utc(T + 1000)
    plan["protocolSha256"] = "a" * 64
    return write_plan(path, plan), plan


def test_frozen_protocol_roles_cannot_be_reassigned_by_later_split(tmp_path):
    path, plan = protocol_capture(tmp_path)
    assert update.run_update(path, tmp_path, tmp_path / "valid", check_only=True)["services"]
    segments = plan["batches"][0]["segments"]
    segments[0]["role"], segments[1]["role"] = segments[1]["role"], segments[0]["role"]
    with pytest.raises(ValueError, match="role differs"):
        update.run_update(write_plan(path, plan), tmp_path, tmp_path / "reassigned", check_only=True)


def test_protocol_mismatch_is_rejected_and_explicit_exclusion_can_remove_data(tmp_path):
    path, plan = protocol_capture(tmp_path)
    plan["protocolSha256"] = "b" * 64
    with pytest.raises(ValueError, match="checksum differs"):
        update.run_update(write_plan(path, plan), tmp_path, tmp_path / "mismatch", check_only=True)
    plan["protocolSha256"] = "a" * 64
    plan["batches"][0]["segments"][0].update(role="excluded", reason="WARMUP")
    update._validate_protocol_roles(plan, {RUN: tmp_path / RUN})


def test_role_boundary_support_is_excluded_after_protocol_validation(tmp_path):
    path, _ = protocol_capture(tmp_path)
    update.run_update(path, tmp_path, tmp_path / "valid", check_only=True)
    _, audit = update.prepare_splits(path, tmp_path)
    crossing = [row for row in audit["windows"] if row["role"] == "calibration"
                and row["startUtc"] < utc(T + 180)]
    assert crossing and all(not row["selected"] and "CROSS_BOUNDARY_SUPPORT" in row["reasons"]
                            for row in crossing)


@pytest.mark.parametrize("marker_location", ("plan", "manifest"))
def test_smoke_capture_is_blocked_even_with_enough_counted_blocks(tmp_path, monkeypatch, marker_location):
    path, plan = capture(tmp_path, annotation=lambda batch: batch.update(
        {"qualification": "smoke-only"} if marker_location == "manifest" else {}))
    plan["updateAsOfUtc"] = utc(T + 1000)
    if marker_location == "plan":
        plan["qualification"] = "smoke-only"
    write_plan(path, plan)
    roles = {role: {"selected": 1000, "nonOverlappingBlocks": minimum}
             for role, minimum in {**update.MINIMUM_BLOCKS, "test": 1}.items()}
    monkeypatch.setattr(update, "prepare_splits", lambda *args, **kwargs: ({}, {"roles": roles}))
    monkeypatch.setattr(update, "train", lambda *args, **kwargs: pytest.fail("Smoke evidence cannot train a candidate"))
    result = update.run_update(path, tmp_path, tmp_path / "smoke")
    assert all(row["status"] == "BLOCKED" and row["trainingBlockers"] == ["SMOKE_ONLY_CAPTURE"]
               and row["missingBlocks"] == {"fit": 0, "calibration": 0, "release_validation": 0}
               for row in result["services"].values())
