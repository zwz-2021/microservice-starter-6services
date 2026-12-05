"""Compatibility and transaction checks for the collector's source-quality history."""
from contextlib import closing
import sqlite3

import pytest

from log_collector import APP_ID, SCHEMA, collect_once, consume, file_id
from log_window import read_log_window
from metrics_snapshot import SERVICES
from test_log_collector import append, request_line


def test_v1_upgrade_keeps_existing_events_and_file_checkpoint(tmp_path):
    service = "cart-service"
    active = tmp_path / f"{service}.log"
    database = tmp_path / "logs.sqlite"
    active.write_bytes(request_line(1))
    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        for statement in SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO input_root VALUES (?)", (str(tmp_path.resolve()),))
        db.execute(f"PRAGMA application_id = {APP_ID}")
        db.execute("PRAGMA user_version = 1")
        identity = file_id(active.stat())
        totals = {"inserted": 0, "rejected": 0, "deferred": 0, "discontinuities": 0}
        consume(db, service, active, identity, {identity}, totals)
        assert totals["inserted"] == 1
        db.commit()
        old_event = tuple(db.execute("SELECT * FROM log_events").fetchone())
        old_cursor = tuple(db.execute("SELECT * FROM log_files").fetchone())

    start, end = "2026-11-29T04:23:00Z", "2026-11-29T04:23:20Z"
    legacy_window = read_log_window(database, service, start, end)
    assert legacy_window["missing_reasons"] == ["no_source_history"]
    assert legacy_window["log_error_count"] is legacy_window["timeout_count"] is None
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)

    report = collect_once(tmp_path, database, observed_at="2026-11-29T13:00:00.000000001+08:00")
    assert report[service]["inserted"] == 0
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("SELECT * FROM log_events").fetchall() == [old_event]
        assert db.execute("SELECT * FROM log_files").fetchall() == [old_cursor]
        assert db.execute("SELECT observed_at FROM log_collection_rounds").fetchall() == [
            ("2026-11-29T05:00:00.000000001Z",)
        ]
        assert {row[0] for row in db.execute("SELECT service FROM log_source_quality")} == set(SERVICES)

    append(active, request_line(2))
    assert collect_once(tmp_path, database, observed_at="2026-11-29T05:00:02Z")[service]["inserted"] == 1
    historical = read_log_window(database, service, start, end)
    assert historical["missing_reasons"] == ["unobserved_start"]
    assert historical["is_missing"] == {"log_error_count": True, "timeout_count": True}
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(DISTINCT request_id), COUNT(*) FROM log_events").fetchone() == (2, 2)


def test_quality_retains_each_services_committed_counts_and_error(tmp_path):
    database = tmp_path / "logs.sqlite"
    cart = tmp_path / "cart-service.log"
    cart.write_bytes(request_line(1))
    archive = tmp_path / "cart-service.log.1.gz"
    archive.touch()  # Source read error after the active file has been scanned.
    product = tmp_path / "product-service.log"
    product.write_bytes(b"broken record\n" + request_line(2, service="product-service"))
    first = collect_once(tmp_path, database, observed_at="2026-11-29T05:00:00Z")
    assert first["cart-service"]["error"] == "gzip_incomplete"
    assert first["cart-service"]["inserted"] == 0
    assert first["product-service"]["rejected"] == first["product-service"]["inserted"] == 1
    assert first["order-service"]["missing"]

    archive.unlink()
    second = collect_once(tmp_path, database, observed_at="2026-11-29T05:00:02Z")
    assert second["cart-service"]["inserted"] == 1
    with closing(sqlite3.connect(database)) as db:
        rounds = db.execute("SELECT id FROM log_collection_rounds ORDER BY id").fetchall()
        assert len(rounds) == 2
        columns = ("service", "inserted", "rejected", "missing", "deferred", "discontinuities", "error")
        for (round_id,), report in zip(rounds, (first, second)):
            rows = db.execute(
                f"SELECT {', '.join(columns)} FROM log_source_quality WHERE round_id=? ORDER BY service",
                (round_id,),
            ).fetchall()
            assert rows == [(service, *(report[service].get(key) for key in columns[1:]))
                            for service in sorted(SERVICES)]


def test_quality_write_failure_rolls_back_events_and_checkpoint_for_that_service(tmp_path):
    database = tmp_path / "logs.sqlite"
    active = tmp_path / "cart-service.log"
    active.write_bytes(request_line(1))
    collect_once(tmp_path, database, observed_at="2026-11-29T05:00:00Z")
    with closing(sqlite3.connect(database)) as db:
        old_cursor = db.execute("SELECT * FROM log_files").fetchall()
        db.execute("""CREATE TRIGGER fail_quality BEFORE INSERT ON log_source_quality
                      WHEN NEW.service = 'cart-service'
                      BEGIN SELECT RAISE(ABORT, 'failed quality insert'); END""")
        db.commit()
    append(active, request_line(2))
    with pytest.raises(sqlite3.DatabaseError, match="failed quality insert"):
        collect_once(tmp_path, database, observed_at="2026-11-29T05:00:02Z")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(*) FROM log_events").fetchone() == (1,)
        assert db.execute("SELECT * FROM log_files").fetchall() == old_cursor
        reported = {service for (service,) in db.execute(
            """SELECT service FROM log_source_quality
               WHERE round_id=(SELECT MAX(id) FROM log_collection_rounds)"""
        )}
        assert reported == set(SERVICES[:SERVICES.index("cart-service")])
        db.execute("DROP TRIGGER fail_quality")
        db.commit()
    retry = collect_once(tmp_path, database, observed_at="2026-11-29T05:00:04Z")
    assert retry["cart-service"]["inserted"] == 1
    window = read_log_window(database, "cart-service", "2026-11-29T05:00:00Z", "2026-11-29T05:00:04Z")
    assert window["missing_reasons"] == ["round_not_collected"]
    assert window["log_error_count"] is window["timeout_count"] is None
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(DISTINCT request_id), COUNT(*) FROM log_events").fetchone() == (2, 2)


def test_bound_log_directory_disappearing_records_an_outage(tmp_path):
    root = tmp_path / "feed"
    root.mkdir()
    (root / "cart-service.log").touch()
    database = tmp_path / "logs.sqlite"
    healthy = collect_once(root, database, observed_at="2026-11-29T05:00:00Z")
    assert not healthy["cart-service"]["missing"]

    root.rename(tmp_path / "disconnected-feed")
    unavailable = collect_once(root, database, observed_at="2026-11-29T05:00:02Z")
    assert all(unavailable[service]["missing"] for service in SERVICES)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute(
            """SELECT missing FROM log_source_quality WHERE service='cart-service' ORDER BY round_id"""
        ).fetchall() == [(0,), (1,)]


def test_collection_clock_rollback_keeps_late_events_available_for_retry(tmp_path):
    database = tmp_path / "logs.sqlite"
    service = "cart-service"
    active = tmp_path / f"{service}.log"
    active.touch()
    poll_time = "2026-11-29T05:00:02Z"
    collect_once(tmp_path, database, observed_at=poll_time)
    append(active, request_line(1, service=service, timestamp="2026-11-29T04:59:00Z"))

    with pytest.raises(ValueError, match="Collection round time cannot precede"):
        collect_once(tmp_path, database, observed_at="2026-11-29T05:00:01.999999999Z")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(*) FROM log_collection_rounds").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM log_events").fetchone() == (0,)

    assert collect_once(tmp_path, database, observed_at=poll_time)[service]["inserted"] == 1
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT timestamp FROM log_events").fetchall() == [("2026-11-29T04:59:00.000000000Z",)]
