"""Replay archived captures and a controlled five-rule timeline across processes."""
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from alert_store import AlertStore
from feature_batch import EVIDENCE, SAMPLES, package
from feature_capture import unix, utc
from test_feature_batch import PAYMENT, PRODUCT, RUN, T, frame, labels


PLATFORM = Path(__file__).resolve().parent
ARCHIVES = PLATFORM.parent / "experiments/samples"


def run_cli(batch, database, *, expect_error=None):
    result = subprocess.run([sys.executable, str(PLATFORM / "rule_replay.py"), str(batch), "--db", str(database)],
                            capture_output=True, text=True, encoding="utf-8", timeout=45)
    if expect_error is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0, result.stdout
        assert expect_error in result.stderr
    return [json.loads(line) for line in result.stdout.splitlines()]


def test_real_phase33_capture_obeys_unrounded_scrape_duration(tmp_path):
    database = tmp_path / "alerts.sqlite"
    output = run_cli(ARCHIVES / "phase33-20261129t110429z", database)
    # Three failed Product scrapes cover 29.999 seconds in the archived evidence.
    # One high CPU sample during recovery also falls short of its trigger duration.
    assert len(output) == 1
    assert output[0]["windows"] == 282
    assert output[0]["opened"] == output[0]["recovered"] == output[0]["platformFaults"] == 0
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM rule_states").fetchone() == (30,)


def test_real_startup_batch_keeps_one_product_episode_through_recovery(tmp_path):
    batch = ARCHIVES / "phase34-startup-20261129t114313z"
    database = tmp_path / "startup.sqlite"
    opened, recovered, summary = run_cli(batch, database)
    assert (summary["windows"], summary["opened"], summary["recovered"]) == (114, 1, 1)
    assert (opened["transition"], recovered["transition"]) == ("OPENED", "RECOVERED")
    assert (opened["id"], opened["service"], opened["rule_id"]) == (recovered["id"], PRODUCT, "TARGET_SCRAPE_FAILED")
    assert (recovered["service"], recovered["rule_id"]) == (PRODUCT, "TARGET_SCRAPE_FAILED")
    breach = unix("2026-11-29T11:43:49.294Z")
    fired = unix("2026-11-29T11:44:34.293Z")
    closed = unix("2026-11-29T11:48:34.281Z")
    assert (opened["observed_at"], recovered["observed_at"]) == (fired, closed)
    [repeat] = run_cli(batch, database)
    assert (repeat["windows"], repeat["opened"], repeat["recovered"]) == (114, 0, 0)
    with closing(sqlite3.connect(database)) as db:
        rows = db.execute("""SELECT id, service, rule_id, first_breach_at, fired_at, recovered_at,
                                    trigger_value, recovery_value FROM alerts""").fetchall()
    assert rows == [(opened["id"], PRODUCT, "TARGET_SCRAPE_FAILED", breach, fired, closed, 0, 1)]


def test_inconsistent_final_window_rejected_before_persisting_earlier_alert(tmp_path):
    batch = tmp_path / "altered"
    shutil.copytree(ARCHIVES / "phase34-startup-20261129t114313z", batch)
    samples = batch / SAMPLES
    # Keep a valid compressed archive and matching manifest checksum, while
    # making its final service window disagree with the retained evidence.
    lines = gzip.decompress(samples.read_bytes()).splitlines(keepends=True)
    last = json.loads(lines[-1])
    last["service.name"] = "wrong-service"
    lines[-1] = (json.dumps(last) + "\n").encode()
    samples.write_bytes(gzip.compress(b"".join(lines)))
    path = batch / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["sha256"][SAMPLES] = hashlib.sha256(samples.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest), encoding="utf-8")
    database = tmp_path / "alerts.sqlite"
    assert run_cli(batch, database, expect_error="Replay mismatch") == []
    assert not database.exists()


def test_platform_failure_invalidates_cached_observations_after_the_query(tmp_path):
    frames = [frame(0), frame(15), {"runId": RUN, "queryUtc": utc(T + 30), "platformFault": "HTTP_ERROR"}]
    for offset in (30, 45, 60, 75):
        frames.append(frame(offset, query_offset=offset + 15))
    for item in frames:
        if "records" in item:
            data = item["records"][PRODUCT]
            data["scrapes"][-1] = [item["t"] - 2, 0]
            data["raw"]["availability"] = 0
    path = tmp_path / "frames.jsonl"
    path.write_text("".join(json.dumps(item) + "\n" for item in frames), encoding="utf-8")
    batch = tmp_path / "batch"
    package(path, labels(), batch)
    database = tmp_path / "alerts.sqlite"
    opened, summary = run_cli(batch, database)
    assert opened["transition"] == "OPENED" and opened["rule_id"] == "TARGET_SCRAPE_FAILED"
    assert (summary["platformFaults"], summary["opened"], summary["recovered"]) == (1, 1, 0)
    # The first scrape read after the failed query predates it. Only +43,
    # +58 and +73 can confirm this outage. Ending the batch keeps it open.
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT first_breach_at, fired_at, recovered_at FROM alerts").fetchall() == [
            (T + 43, T + 73, None)]


def controlled_batch(directory):
    frames_file = directory / "controlled.jsonl"
    with frames_file.open("w", encoding="utf-8") as output:
        for offset in range(0, 391, 15):
            item = frame(offset)
            if offset < 210:
                records = item["records"]
                records[PRODUCT]["raw"]["availability"] = 0
                records[PRODUCT]["scrapes"][-1][1] = 0
                records["cart-service"]["raw"]["p95_latency_seconds"] = 4.0
                # Payment has only two requests per window. Evaluate its CPU and
                # heap independently of the high raw HTTP measurements.
                records[PAYMENT]["raw"].update(cpu_usage=0.96, jvm_memory_ratio=0.97, p95_latency_seconds=4.0)
                for service in ("order-service", PAYMENT):
                    record = records[service]
                    errors = record["raw"]["request_count_estimate"] * 0.5
                    record["raw"].update(error_rate=0.5, error_count_estimate=errors, errors_5xx_per_second=errors / 120)
                    record["source_times"]["http_5xx"] = record["source_times"]["http_count"]
            output.write(json.dumps(item) + "\n")
    batch = directory / "batch"
    package(frames_file, labels(end=390), batch)
    return batch


def test_failed_close_then_restart_and_replay_keep_original_episodes(tmp_path):
    batch = controlled_batch(tmp_path)
    database = tmp_path / "alerts.sqlite"
    with AlertStore(database):
        pass
    with closing(sqlite3.connect(database)) as db:
        db.execute("""CREATE TRIGGER fail_before_close BEFORE UPDATE OF recovered_at ON alerts
                      BEGIN SELECT RAISE(ABORT, 'controlled recovery write failure'); END""")
        db.commit()
        # Five incidents open, remain active across multiple observations and
        # survive the failed recovery transaction and the worker's exit.
        opened = run_cli(batch, database, expect_error="controlled recovery write failure")
        expected = {
            (PRODUCT, "TARGET_SCRAPE_FAILED"): (0, 0, 30, 30),
            ("cart-service", "HTTP_P95_HIGH"): (4.0, 1.0, 60, 120),
            ("order-service", "HTTP_5XX_HIGH"): (0.5, 0.05, 60, 120),
            (PAYMENT, "PROCESS_CPU_HIGH"): (0.96, 0.85, 120, 120),
            (PAYMENT, "JVM_HEAP_HIGH"): (0.97, 0.85, 180, 180),
        }
        assert len(opened) == len(expected)
        assert all(event["transition"] == "OPENED" for event in opened)
        identities = {(event["service"], event["rule_id"]): event["id"] for event in opened}
        assert identities.keys() == expected.keys()
        assert set(db.execute("SELECT id, recovered_at FROM alerts")) == {(i, None) for i in identities.values()}
        db.execute("DROP TRIGGER fail_before_close")
        db.commit()

        *closed, summary = run_cli(batch, database)
        assert (summary["windows"], summary["opened"], summary["recovered"]) == (27 * 6, 0, 5)
        assert len(closed) == len(expected)
        assert all(event["transition"] == "RECOVERED" for event in closed)
        assert {(event["service"], event["rule_id"]): event["id"] for event in closed} == identities

        db.row_factory = sqlite3.Row
        episodes = [dict(row) for row in db.execute("SELECT * FROM alerts ORDER BY id")]
        with gzip.open(batch / SAMPLES, "rt", encoding="utf-8") as samples:
            windows = {(w["queryUtc"], w["service.name"]): w for w in map(json.loads, samples)}
        with gzip.open(batch / EVIDENCE, "rt", encoding="utf-8") as source:
            records = {item["queryUtc"]: item["records"] for item in map(json.loads, source)}
        for episode in episodes:
            key = (episode["service"], episode["rule_id"])
            trigger_value, threshold, trigger_duration, recovery_duration = expected[key]
            assert episode["id"] == identities[key]
            assert (episode["trigger_value"], episode["threshold"]) == (trigger_value, threshold)
            assert episode["first_breach_at"] == T
            assert episode["fired_at"] == T + trigger_duration
            assert episode["recovered_at"] == T + 210 + recovery_duration
            for column, time_column, value_column in [("trigger_evidence", "fired_at", "trigger_value"),
                                                      ("recovery_evidence", "recovered_at", "recovery_value")]:
                ref = json.loads(episode[column])
                assert (ref["artifact"], ref["runId"], ref["service.name"]) == (EVIDENCE, RUN, episode["service"])
                sample = windows[ref["queryUtc"], ref["service.name"]]
                assert ref["window_start"] == sample["window_start"] and ref["window_end"] == sample["window_end"]
                assert unix(ref["queryUtc"]) == episode[time_column]
                assert sample["features"][ref["feature"]]["value"] == episode[value_column]
                record = records[ref["queryUtc"]][ref["service.name"]]
                observed = record["scrapes"][-1][1] if ref["feature"] == "availability" else record["raw"][ref["feature"]]
                assert observed == episode[value_column]

        [again] = run_cli(batch, database)
        assert again["opened"] == again["recovered"] == 0
        assert [dict(row) for row in db.execute("SELECT * FROM alerts ORDER BY id")] == episodes
