"""Compare live capture and archived alert processing, including interrupted appends."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import subprocess
import sys

import pytest

import rule_stream
from feature_capture import utc
from rule_replay import replay_rules
from rule_stream import read_frames, stream_rules
from test_feature_batch import PRODUCT, RUN, T, frame
from test_rule_replay import controlled_batch


def test_follow_waits_for_newline_and_handles_split_utf8(tmp_path, monkeypatch):
    path = tmp_path / "frames.jsonl"
    raw = '{"runId":"测试"}'.encode()
    path.write_bytes(raw[:11])  # Split the first multi-byte character.
    appends = iter([raw[11:], b"\n", b'{"next":true}\n'])

    def append(_seconds):
        with path.open("ab") as out:
            out.write(next(appends))

    monkeypatch.setattr(rule_stream.time, "sleep", append)
    with path.open("rb") as stream:
        frames = read_frames(stream, follow=True)
        assert next(frames) == {"runId": "测试"}
        assert next(frames) == {"next": True}


def _down(offset, query_offset=None):
    item = frame(offset, query_offset)
    item["records"][PRODUCT]["scrapes"][-1][1] = item["records"][PRODUCT]["raw"]["availability"] = 0
    return item


def test_follow_cli_emits_committed_open_and_recovery_while_file_is_still_growing(tmp_path):
    path = tmp_path / "ongoing.jsonl"
    db = tmp_path / "alerts.sqlite"
    path.touch()
    with ThreadPoolExecutor(max_workers=1) as reader:
        process = subprocess.Popen([sys.executable, rule_stream.__file__, str(path), "--db", str(db), "--follow"],
                                   stdout=subprocess.PIPE, text=True, encoding="utf-8")
        try:
            with path.open("ab") as out:
                for offset in (0, 15, 30):
                    out.write(json.dumps(_down(offset)).encode() + b"\n")
                recovery = json.dumps(frame(45)).encode()
                out.write(recovery[:50])
            opened = json.loads(reader.submit(process.stdout.readline).result(timeout=15))
            assert opened["transition"] == "OPENED" and opened["observed_at"] == T + 30
            with closing(sqlite3.connect(db)) as result:
                assert result.execute("SELECT id, recovered_at FROM alerts").fetchone() == (opened["id"], None)
            with path.open("ab") as out:
                out.write(recovery[50:] + b"\n")
                for offset in (60, 75):
                    out.write(json.dumps(frame(offset)).encode() + b"\n")
            closed = json.loads(reader.submit(process.stdout.readline).result(timeout=15))
            assert (closed["transition"], closed["id"], closed["observed_at"]) == ("RECOVERED", opened["id"], T + 75)
            assert process.poll() is None
        finally:
            process.terminate()
            process.wait(timeout=10)
            process.stdout.close()


def test_restart_after_partial_line_reuses_event_and_reconstructs_capture_history(tmp_path):
    path = tmp_path / "raw.jsonl"
    db = tmp_path / "alerts.sqlite"
    records = [_down(0), _down(0, 5), _down(15),
               {"runId": RUN, "queryUtc": utc(T + 30), "platformFault": "HTTP_ERROR"},
               _down(45), _down(60), _down(75)]
    path.write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
    healthy = json.dumps(frame(90)).encode()
    with path.open("ab") as out:
        out.write(healthy[:50])
    events = []
    with pytest.raises(ValueError, match="Incomplete capture line 8"):
        stream_rules(path, db, emit=events.append)
    opened, = map(json.loads, events)
    assert (opened["transition"], opened["observed_at"]) == ("OPENED", T + 75)
    with path.open("ab") as out:
        out.write(healthy[50:] + b"\n")
        for offset in (105, 120):
            out.write(json.dumps(frame(offset)).encode() + b"\n")
    events = []
    summary = stream_rules(path, db, emit=events.append)
    closed, = map(json.loads, events)
    assert (closed["id"], closed["transition"], closed["observed_at"]) == (opened["id"], "RECOVERED", T + 120)
    assert summary == {"windows": 8 * 6, "platformFaults": 1, "opened": 0, "recovered": 1}
    with closing(sqlite3.connect(db)) as result:
        first, trigger_ref, recovery_ref = result.execute(
            "SELECT first_breach_at, trigger_evidence, recovery_evidence FROM alerts").fetchone()
        assert first == T + 45
        for ref, offset in ((trigger_ref, 75), (recovery_ref, 120)):
            assert (json.loads(ref)["artifact"], json.loads(ref)["runId"],
                    json.loads(ref)["queryUtc"]) == (path.name, RUN, utc(T + offset))


def test_live_windows_match_replay_for_all_five_rules(tmp_path):
    archive = controlled_batch(tmp_path)
    path = tmp_path / "controlled.jsonl"
    streamed, replayed = [], []
    summary = stream_rules(path, tmp_path / "stream.db", emit=streamed.append)
    assert summary == replay_rules(archive, tmp_path / "batch.db", emit=replayed.append)
    assert summary["opened"] == summary["recovered"] == 5
    assert streamed == replayed


def test_empty_capture_and_database_cannot_be_the_same_file(tmp_path):
    path = tmp_path / "frames.jsonl"
    path.touch()
    with pytest.raises(ValueError, match="different paths"):
        stream_rules(path, path)
    assert path.read_bytes() == b""


@pytest.mark.parametrize("invalid", ["different_run", "older_query", "missing_service", "bad_json"])
def test_rejects_invalid_capture_before_applying_that_frame(tmp_path, invalid):
    path = tmp_path / "frames.jsonl"
    db = tmp_path / "alerts.sqlite"
    broken = frame(15)
    if invalid == "different_run":
        broken["runId"] += "-two"
    elif invalid == "older_query":
        broken["queryUtc"] = utc(T)
    elif invalid == "missing_service":
        del broken["logs"][PRODUCT]
    line = "{" if invalid == "bad_json" else json.dumps(broken)
    path.write_text(json.dumps(frame(0)) + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        stream_rules(path, db)
    with closing(sqlite3.connect(db)) as result:
        assert result.execute("SELECT DISTINCT last_window_end FROM rule_states").fetchall() == [(T,)]
