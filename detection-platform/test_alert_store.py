"""Exercise service-window transactions, committed notifications and SQLite ownership."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from threading import Barrier

import pytest

from alert_store import AlertStore
from feature_capture import utc
from feature_window import build_feature_window
from log_collector import collect_once
from test_feature_window import SERVICE, T, source


def window(offset, up, service=SERVICE):
    t = T + offset
    data = source(t)
    data["raw"]["availability"] = data["scrapes"][-1][1] = up
    row = build_feature_window(service, t, data)
    return {**row, "runId": "test-episode", "queryUtc": utc(t)}


def test_resume_pending_firing_and_recovering_then_open_a_distinct_episode(tmp_path):
    path = tmp_path / "alerts.sqlite"
    opening = window(30, 0)
    with AlertStore(path) as store:
        assert store.process_window(window(0, 0)) == []
        assert store.process_window(window(15, 0)) == []
    with AlertStore(path) as store:
        opened, = store.process_window(opening)
        assert opened == {"transition": "OPENED", "id": 1, "service": SERVICE, "rule_id": "TARGET_SCRAPE_FAILED",
                          "observed_at": T + 30, "value": 0, "threshold": 0}
        assert not store.process_window(window(45, 0))
    with AlertStore(path) as store:
        assert not store.process_window(window(60, 1))
        assert not store.process_window(window(75, 1))
        assert not store.process_window(opening)
        assert not store.process_window({**opening, "queryUtc": utc(T + 84)})
        store.interrupt(utc(T + 60))  # Replayed old interruption cannot erase the confirmed observations.
    with AlertStore(path) as store:
        recovered, = store.process_window(window(90, 1))
        assert (recovered["id"], recovered["transition"], recovered["value"], recovered["threshold"]) == (1, "RECOVERED", 1, 1)
        assert not store.process_window(window(90, 1))
        for offset in (105, 120):
            assert not store.process_window(window(offset, 0))
        again, = store.process_window(window(135, 0))
        assert (again["id"], again["transition"]) == (2, "OPENED")

        first, second = store.db.execute("SELECT * FROM alerts ORDER BY id")
        assert (first["first_breach_at"], first["fired_at"], first["recovered_at"]) == (T, T + 30, T + 90)
        assert (first["trigger_value"], first["threshold"], first["recovery_threshold"], first["recovery_value"]) == (0, 0, 1, 1)
        for key, row in (("trigger_evidence", opening), ("recovery_evidence", window(90, 1))):
            assert json.loads(first[key]) == {
                "artifact": "evidence.jsonl.gz", "runId": row["runId"], "queryUtc": row["queryUtc"],
                "service.name": row["service.name"], "window_start": row["window_start"],
                "window_end": row["window_end"], "feature": "availability"}
        assert second["recovered_at"] is None


@pytest.mark.parametrize("transition", ["OPENED", "RECOVERED"])
def test_constraint_failure_at_commit_rolls_back_entire_window_then_retries(tmp_path, transition):
    path = tmp_path / "alerts.sqlite"
    with AlertStore(path) as store:
        store.process_window(window(0, 0))
        store.process_window(window(15, 0))
        if transition == "OPENED":
            row, sql = window(30, 0), "AFTER INSERT"
        else:
            store.process_window(window(30, 0))
            store.process_window(window(45, 1))
            store.process_window(window(60, 1))
            row, sql = window(75, 1), "AFTER UPDATE OF recovered_at"
        before = list(store.db.execute("SELECT * FROM rule_states ORDER BY rule_id"))
        alerts = list(store.db.execute("SELECT * FROM alerts"))
        # The deferred foreign key rejects COMMIT after the event and all five checkpoints were written.
        store.db.execute("CREATE TABLE require_episode (id INTEGER REFERENCES alerts(id) DEFERRABLE INITIALLY DEFERRED)")
        store.db.execute(f"CREATE TRIGGER fail_commit {sql} ON alerts BEGIN INSERT INTO require_episode VALUES (-1); END")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            store.process_window(row)
        assert list(store.db.execute("SELECT * FROM rule_states ORDER BY rule_id")) == before
        assert list(store.db.execute("SELECT * FROM alerts")) == alerts
        store.db.execute("DROP TRIGGER fail_commit")
        change, = store.process_window(row)
        assert (change["transition"], change["id"]) == (transition, 1)
        assert not store.process_window(row)


def test_platform_interruption_breaks_recovery_and_repeated_interruption_is_inert(tmp_path):
    with AlertStore(tmp_path / "alerts.sqlite") as store:
        for offset in (0, 15, 30):
            store.process_window(window(offset, 0))
        store.process_window(window(45, 1))
        store.interrupt(utc(T + 60))
        for offset in (75, 90):
            assert not store.process_window(window(offset, 1))
            store.interrupt(utc(T + 60))
        closed, = store.process_window(window(105, 1))
        assert (closed["transition"], closed["id"], closed["observed_at"]) == ("RECOVERED", 1, T + 105)
        assert store.db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1


def test_two_writers_return_only_one_committed_open_transition(tmp_path):
    path = tmp_path / "alerts.sqlite"
    with AlertStore(path) as store:
        store.process_window(window(0, 0))
        store.process_window(window(15, 0))
    start = Barrier(2)

    def process():
        with AlertStore(path) as store:
            start.wait(timeout=10)
            return store.process_window(window(30, 0))

    with ThreadPoolExecutor(max_workers=2) as pool:
        writers = [pool.submit(process) for _ in range(2)]
        changes = [event for writer in writers for event in writer.result(timeout=15)]
    assert [(event["id"], event["transition"]) for event in changes] == [(1, "OPENED")]


@pytest.mark.parametrize("other", ["log_db", "foreign", "future"])
def test_refuses_to_mutate_an_unrelated_or_unknown_database(tmp_path, other):
    path = tmp_path / "other.sqlite"
    if other == "log_db":
        collect_once(tmp_path, path, observed_at=utc(T))
    else:
        with closing(sqlite3.connect(path)) as db:
            if other == "foreign":
                db.execute("CREATE TABLE existing (id INTEGER)")
            else:
                db.execute("PRAGMA user_version=99")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="alert database"):
        with AlertStore(path):
            pytest.fail("Opened an incompatible database")
    assert path.read_bytes() == before
