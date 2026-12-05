"""Exercise the prediction-only stream with real source-to-feature reconstruction."""
import json

import pytest

from feature_capture import utc
from if_registry import Registry
from if_stream import stream_if
from metrics_snapshot import SERVICES
from test_feature_batch import RUN, T, frame
from test_if_registry import NOW, SERVICE, activate, candidate, vectors
from test_feature_window import logs, source


def raw_frame(t=NOW):
    return {"runId": "controlled-stream", "queryUtc": utc(t), "t": t,
            "records": {service: source(t, requests=240) for service in SERVICES},
            "logs": {service: logs(t, service) for service in SERVICES}}


def write_frames(path, frames):
    path.write_text("".join(json.dumps(row) + "\n" for row in frames), encoding="utf-8")


def test_cold_start_duplicate_evaluation_and_platform_failure_keep_null_scores(tmp_path):
    capture = tmp_path / "frames.jsonl"
    write_frames(capture, [frame(0), frame(0, 5), {"runId": RUN, "queryUtc": utc(T + 15),
                                                "platformFault": "HTTP_ERROR"}, frame(30)])
    lines = []
    summary = stream_if(capture, Registry(tmp_path / "registry", tmp_path), replay=True, emit=lines.append)
    assert summary == {"windows": 12, "platformFaults": 1, "activeScored": 0, "shadowScored": 0, "replay": True}
    rows = list(map(json.loads, lines))
    assert len(rows) == 13
    assert all(row["emitsAlerts"] is False for row in rows)
    assert all(row["replay"] is True for row in rows)
    assert all(row["active"]["mode"] == "rules_only" for row in rows if "active" in row)


def test_active_and_shadow_receive_identical_fresh_input_and_low_flow_is_gated(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    version = activate(registry, candidate(tmp_path / "candidate", vectors))
    capture = tmp_path / "frames.jsonl"
    write_frames(capture, [raw_frame()])
    lines = []
    summary = stream_if(capture, registry, shadow_versions={SERVICE: version}, clock=lambda: NOW + 3,
                        emit=lines.append)
    assert summary["activeScored"] == summary["shadowScored"] == 1
    assert summary["replay"] is False
    product = next(row for row in map(json.loads, lines) if row["service"] == SERVICE)
    assert product["replay"] is False
    assert product["active"]["score"] == product["shadow"]["score"]
    assert product["active"]["version"] == product["shadow"]["version"] == version
    assert product["shadow"]["mode"] == "shadow"
    low = raw_frame(NOW + 15)
    low["records"][SERVICE] = source(NOW + 15, requests=20)
    write_frames(capture, [low])
    lines.clear()
    stream_if(capture, registry, replay=True, emit=lines.append)
    product = next(row for row in map(json.loads, lines) if row["service"] == SERVICE)
    assert product["active"]["score"] is None
    assert "LOW_TRAFFIC" in product["qualityReasons"]


def test_live_backlog_cannot_use_archived_timestamp_as_current_time(tmp_path, vectors):
    registry = Registry(tmp_path / "registry", tmp_path)
    activate(registry, candidate(tmp_path / "candidate", vectors))
    capture = tmp_path / "frames.jsonl"
    write_frames(capture, [raw_frame()])
    lines = []
    stream_if(capture, registry, clock=lambda: NOW + 46, emit=lines.append)
    product = next(row for row in map(json.loads, lines) if row["service"] == SERVICE)
    assert product["active"]["reason"] == "CAPTURE_STALE_OR_IN_FUTURE"


def test_partial_or_mixed_run_capture_is_not_silently_accepted(tmp_path):
    capture = tmp_path / "frames.jsonl"
    capture.write_text('{"incomplete":', encoding="utf-8")
    registry = Registry(tmp_path / "registry", tmp_path)
    with pytest.raises(ValueError, match="Incomplete capture"):
        stream_if(capture, registry, emit=lambda line: None)
    other = raw_frame(NOW + 15)
    other["runId"] = "different-run"
    write_frames(capture, [raw_frame(), other])
    with pytest.raises(ValueError, match="one run"):
        stream_if(capture, registry, replay=True, emit=lambda line: None)
