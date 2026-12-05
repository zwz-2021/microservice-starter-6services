"""A bounded supervisor stop must not truncate an in-flight evidence frame."""
import json
import sys

import feature_capture


def test_stop_during_query_commits_complete_frame_and_does_not_query_again(tmp_path, monkeypatch):
    stop, output = tmp_path / "stop", tmp_path / "frames.jsonl"
    calls = []
    def capture(*args):
        calls.append(args)
        stop.touch()
        return {"runId": "graceful", "queryUtc": feature_capture.utc(100), "platformFault": "TEST"}
    monkeypatch.setattr(feature_capture, "capture_round", capture)
    monkeypatch.setattr(sys, "argv", ["feature_capture.py", "--run-id", "graceful", "--log-db", "unused",
                                    "--start", feature_capture.utc(100), "--output", str(output), "--stop-file", str(stop)])
    feature_capture.main()
    assert len(calls) == 1
    assert output.read_bytes().endswith(b"\n")
    assert json.loads(output.read_text())["runId"] == "graceful"


def test_existing_stop_prevents_queries(tmp_path, monkeypatch):
    stop, output = tmp_path / "stop", tmp_path / "frames.jsonl"
    stop.touch()
    def unexpected(*args):
        raise AssertionError("No queries may begin after stop")
    monkeypatch.setattr(feature_capture, "capture_round", unexpected)
    monkeypatch.setattr(sys, "argv", ["feature_capture.py", "--run-id", "graceful", "--log-db", "unused",
                                    "--output", str(output), "--stop-file", str(stop)])
    feature_capture.main()
    assert output.read_bytes() == b""
