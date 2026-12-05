"""Offline day-update orchestration: sealed supplement, 256-block gate and replay."""
import json

import pytest

import product_fit_update as update
from feature_batch import package
from feature_capture import unix, utc
from test_feature_batch import T, frame, labels, load
from test_product_if_data import capture


def supplement(root, run, offset, *, review_delay=225):
    archive = root / run
    intervals = [{"startUtc": utc(T + offset + 285), "endUtc": utc(T + offset + 300),
                  "reason": "driver_interrupted"}, {"startUtc": utc(T + offset + 300),
                                                     "endUtc": utc(T + offset + 320), "requests": 1}]
    batch = {**labels(), "runId": run, "startUtc": utc(T + offset), "endUtc": utc(T + offset + 375),
             "reviewedUtc": utc(T + offset + 375 + review_delay), "productProcessStartedUtc": utc(T + offset - 130),
             "warmupCompletedUtc": utc(T + offset + 15), "invalidOrIncompleteIntervals": intervals,
             "loads": [load("normal", offset, offset + 375)]}
    frames = root / (run + ".jsonl")
    with frames.open("w", encoding="utf-8") as stream:
        for t in range(offset, offset + 361, 15):
            print(json.dumps({**frame(t, t + 8), "runId": run}), file=stream)
    package(frames, batch, archive)
    return archive


def test_appends_only_fit_pins_sources_and_replays_blocked_snapshot(tmp_path, monkeypatch):
    base, plan = capture(tmp_path)
    paths = [supplement(tmp_path, "supplement-1", 1800), supplement(tmp_path, "supplement-2", 3600)]
    workspace = tmp_path / "snapshot"
    monkeypatch.setattr(update, "train", lambda *args: pytest.fail("training before 256 fit blocks"))
    as_of = utc(T + 5000)
    result = update.run_update(base, tmp_path, paths, as_of, workspace)
    assert result["status"] == "BLOCKED" and result["candidate"] is None
    assert not (workspace / "candidate").exists()
    frozen = json.loads((workspace / update.PLAN).read_text(encoding="utf-8"))
    assert frozen["batches"][:len(plan["batches"])] == plan["batches"]
    extras = frozen["batches"][len(plan["batches"]):]
    assert [b["runId"] for b in extras] == [p.name for p in paths]
    assert all([s["role"] for s in b["segments"]] == ["fit"] for b in extras)
    assert all([s["reason"] for s in b["exclusions"]] == [
        "STARTUP_WARMUP", "driver_interrupted", "PRODUCT_LOAD_UNCONFIRMED"] for b in extras)
    assert result["roles"]["fit"]["nonOverlappingBlocks"] == 6
    assert result["missingBlocks"]["fit"] == 250
    assert result["roles"]["fit"]["nonOverlappingBlocksByLoad"] == {"normal": 6}
    assert result["roles"]["fit"]["exclusions"]["PRODUCT_LOAD_UNCONFIRMED"] == 10
    assert result["trainingBlockers"] == ["INSUFFICIENT_NONOVERLAPPING_FIT_BLOCKS"]
    assert update.replay_update(workspace, tmp_path / "rerun", check_only=True) == result
    assert not list(workspace.rglob("*.gz"))
    with pytest.raises(ValueError, match="duplicate run"):
        update.run_update(base, tmp_path, paths * 2, as_of, workspace)
    frozen["batches"][0]["segments"][0]["role"] = "test"
    (workspace / update.PLAN).write_text(json.dumps(frozen), encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        update.replay_update(workspace, tmp_path / "tampered")


@pytest.mark.parametrize(("blocks", "calibration", "release", "test", "status"), [
    (255, 24, 23, 16, "BLOCKED"),
    (256, 1, 23, 16, "BLOCKED"),
    (256, 24, 0, 16, "BLOCKED"),
    (256, 24, 23, 0, "BLOCKED"),
    (256, 24, 23, 16, "READY_TO_TRAIN"),
])
def test_gate_uses_blocks_not_windows_and_does_not_require_release_size_to_train(
        tmp_path, monkeypatch, blocks, calibration, release, test, status):
    base, _ = capture(tmp_path)
    new = supplement(tmp_path, "new-fit", 1800)
    workspace = tmp_path / "update"
    as_of = utc(T + 3000)
    roles = {role: {"selected": n, "eligible": 2000, "nonOverlappingBlocks": b,
                    "nonOverlappingBlocksByLoad": {"normal": b}}
             for role, n, b in (("fit", blocks, blocks), ("calibration", calibration, min(3, calibration)),
                                ("release_validation", release, min(3, release)), ("test", test, min(2, test)))}
    monkeypatch.setattr(update, "prepare_splits", lambda *_: ({}, {"updateAsOfUtc": as_of, "roles": roles}))
    calls = []
    monkeypatch.setattr(update, "train", lambda *args: calls.append(args))
    checked = update.run_update(base, tmp_path, [new], as_of, workspace, check_only=True)
    assert checked["status"] == status and not calls
    result = update.run_update(base, tmp_path, [new], as_of, workspace)
    if status == "READY_TO_TRAIN":
        assert result["status"] == "OFFLINE_CANDIDATE" and len(calls) == 1
        plan, archives, out = calls[0]
        assert plan == workspace / update.PLAN and archives[new.name] == new
        assert out == workspace / "candidate" and result["missingBlocks"]["release_validation"] == 97
    else:
        assert result["trainingBlockers"] and not calls


def test_24h_cutoff_blocks_training_and_reports_absent_load_blocks(tmp_path):
    base, _ = capture(tmp_path)
    new = supplement(tmp_path, "new-fit", 1800)
    result = update.run_update(base, tmp_path, [new], utc(T + 2 * 86400), tmp_path / "old")
    assert result["roles"]["fit"]["nonOverlappingBlocksByLoad"] == {"normal": 0}
    assert result["roles"]["fit"]["exclusions"]["UPDATE_SUPPORT_BEFORE_24H"] > 0
    assert result["missingBlocks"] == {"fit": 256, "calibration": 100, "release_validation": 100}


def test_partially_mature_archive_keeps_early_windows_and_excludes_unreviewed_tail(tmp_path):
    base, _ = capture(tmp_path)
    new = supplement(tmp_path, "partial-review", 1800, review_delay=30)
    workspace = tmp_path / "partial"
    update.run_update(base, tmp_path, [new], utc(T + 2600), workspace, check_only=True)
    locations = json.loads((workspace / update.LOCATIONS).read_bytes())
    _, audit = update.prepare_splits(workspace / update.PLAN, {k: workspace / v for k, v in locations.items()})
    windows = [row for row in audit["windows"] if row["runId"] == new.name]
    # This archive's review is at t=2205. End times through t=2025 have matured.
    assert any(row["selected"] for row in windows)
    assert all("LABEL_NOT_MATURE" not in r["reasons"] for r in windows if unix(r["endUtc"]) <= T + 2025)
    tail = [r for r in windows if unix(r["endUtc"]) > T + 2025]
    assert tail and all(not r["selected"] and "LABEL_NOT_MATURE" in r["reasons"] for r in tail)


def test_explicit_holdout_protocol_cannot_be_reassigned_to_fit(tmp_path):
    path = supplement(tmp_path, "unready", 1800)
    original = json.loads((path / "manifest.json").read_bytes())
    (path / "manifest.json").write_text(json.dumps({**original, "protocol": {"role": "test"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="normal fit workload"):
        update._fit_batch(path)
