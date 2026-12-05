"""Filesystem regression tests for the detection platform's incremental log reader."""
from collections import Counter
from contextlib import closing, contextmanager
import gzip
import json
from pathlib import Path
import sqlite3
from uuid import UUID

import pytest

from log_collector import collect_once


def request_line(number, service="cart-service", **extra):
    event = {
        "timestamp": "2026-11-29T04:23:11.123456789Z",
        "service": service,
        "level": "INFO",
        "traceId": None,
        "errorType": None,
        "message": "http_request",
        "environment": "test",
        "logger": "local.ms.support.RequestLog",
        "requestId": str(UUID(int=number)),
        "method": "POST",
        "route": "/api/cart/items",
        "status": 200,
        "durationMs": 13,
    }
    event.update(extra)
    return json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n"


def append(path, data):
    with path.open("ab") as stream:
        stream.write(data)


def stored_events(database):
    with closing(sqlite3.connect(database)) as conn:
        return list(conn.execute("SELECT service, message, request_id FROM log_events"))


def requests(*numbers, service="cart-service"):
    return [(service, "http_request", str(UUID(int=number))) for number in numbers]


def test_restart_resumes_at_complete_utf8_line_and_preserves_separate_events(tmp_path):
    log = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    background = {
        "timestamp": "2026-11-29T04:25:17Z", "service": "cart-service", "level": "INFO",
        "message": "应用准备就绪", "environment": "test", "traceId": None, "errorType": None,
        "logger": "local.ms.cart.CartApplication",
    }
    line = json.dumps(background, ensure_ascii=False).encode("utf-8") + b"\r\n"
    split_at = line.index("应".encode("utf-8")) + 1
    log.write_bytes(request_line(1) + line[:split_at])

    first = collect_once(tmp_path, db)
    assert first["cart-service"]["inserted"] == 1
    assert first["cart-service"]["rejected"] == 0
    assert first["payment-service"]["missing"]
    assert stored_events(db) == requests(1)
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 0

    # The same background record can be emitted twice, even at the same timestamp.
    append(log, line[split_at:] + line + request_line(2))
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 3
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(
        requests(1, 2) + [("cart-service", "application_log", None)] * 2
    )


@pytest.mark.parametrize("rotation", ["rename", "compress"])
def test_rotation_between_runs_includes_unread_tail_and_skips_committed_prefix(tmp_path, rotation):
    active = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    active.write_bytes(request_line(1))
    collect_once(tmp_path, db)
    append(active, request_line(2))
    if rotation == "rename":
        active.rename(tmp_path / "cart-service.log.1")
    else:
        with gzip.open(tmp_path / "cart-service.log.2026-11-29.0.gz", "wb") as archive:
            archive.write(active.read_bytes())
        active.unlink()
    active.write_bytes(request_line(3))
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 2
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 0
    assert Counter(stored_events(db)) == Counter(requests(1, 2, 3))


def test_late_append_to_renamed_log_survives_a_second_rotation(tmp_path):
    active = tmp_path / "cart-service.log"
    rotated = tmp_path / "cart-service.log.1"
    db = tmp_path / "checkpoint.sqlite"
    active.write_bytes(request_line(1))
    collect_once(tmp_path, db)
    queued = request_line(2)
    append(active, queued[:-8])
    active.rename(rotated)
    active.write_bytes(request_line(3))
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(requests(1, 3))

    # A writer finishes its last record after the rotator renames that file.
    append(rotated, queued[-8:])
    rotated.rename(tmp_path / "cart-service.log.2")
    append(active, request_line(4))
    active.rename(rotated)
    active.write_bytes(request_line(5))
    collect_once(tmp_path, db)
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(requests(1, 2, 3, 4, 5))


def test_malformed_and_mislabelled_lines_do_not_hide_following_service_events(tmp_path):
    log = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    log.write_bytes(
        b"Agent diagnostic\n" + b'\xff\n' + request_line(1, service="payment-service") + request_line(2)
    )
    (tmp_path / "payment-service.log").write_bytes(request_line(3, service="payment-service"))
    first = collect_once(tmp_path, db)
    assert first["cart-service"]["rejected"] == 3
    assert first["cart-service"]["inserted"] == 1
    assert not first["payment-service"]["missing"]
    assert collect_once(tmp_path, db)["cart-service"]["rejected"] == 0
    assert Counter(stored_events(db)) == Counter(requests(2) + requests(3, service="payment-service"))


def test_a_missing_source_can_appear_later_and_only_safe_fields_are_persisted(tmp_path):
    db = tmp_path / "checkpoint.sqlite"
    assert collect_once(tmp_path, db)["cart-service"]["missing"]
    log = tmp_path / "cart-service.log"
    marker = "synthetic-private-marker"
    log.write_bytes(
        request_line(1, httpHeaders={"Authorization": marker})
        + request_line(2, message=f"background diagnostic {marker}")
        + f"unstructured diagnostic {marker}\n".encode()
    )
    report = collect_once(tmp_path, db)["cart-service"]
    assert not report["missing"]
    assert report["inserted"] == 2
    assert report["rejected"] == 1
    with closing(sqlite3.connect(db)) as conn:
        assert marker not in "\n".join(conn.iterdump())


def test_event_write_failure_does_not_commit_the_failed_lines_checkpoint(tmp_path):
    log = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    log.write_bytes(request_line(1))
    collect_once(tmp_path, db)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            """CREATE TRIGGER fail_event BEFORE INSERT ON log_events
               WHEN NEW.request_id = '00000000-0000-0000-0000-000000000003'
               BEGIN SELECT RAISE(ABORT, 'failed event insert'); END"""
        )
        conn.commit()
    append(log, request_line(2) + request_line(3))
    with pytest.raises(sqlite3.DatabaseError, match="failed event insert"):
        collect_once(tmp_path, db)
    assert stored_events(db) == requests(1)

    with closing(sqlite3.connect(db)) as conn:
        conn.execute("DROP TRIGGER fail_event")
        conn.commit()
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(requests(1, 2, 3))


@pytest.mark.parametrize("prior_checkpoint", [True, False])
def test_scan_during_native_to_gzip_handoff_does_not_ingest_both_copies(tmp_path, prior_checkpoint):
    active = tmp_path / "cart-service.log"
    archive = tmp_path / "cart-service.log.2026-11-29.0.gz"
    db = tmp_path / "checkpoint.sqlite"
    active.write_bytes(request_line(1))
    if prior_checkpoint:
        collect_once(tmp_path, db)
    append(active, request_line(2))
    with gzip.open(archive, "wb") as out:
        out.write(active.read_bytes())
    # A valid gzip trailer is already visible but its source still exists.
    collect_once(tmp_path, db)
    active.unlink()
    active.write_bytes(request_line(3))
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(requests(1, 2, 3))


def test_docker_wrapper_uses_application_time_and_redacts_untrusted_fields(tmp_path):
    log = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    private = "private-test-marker"
    trace_id = "abcdef0123456789abcdef0123456789"
    request = request_line(
        1, timestamp="2026-11-29T12:23:11.000000017+08:00",
        route=f"/api/cart/items/{private}", method="POST", level="ERROR", traceId=trace_id,
        status=503, errorType="DB_CONNECTION_FAILURE", requestId=private, durationMs=751,
    ).decode()
    wrapped = {"log": request, "stream": "stdout", "time": "2026-11-29T07:00:00Z"}
    log.write_bytes(
        json.dumps(wrapped).encode() + b"\n"
        + request_line(2, errorType={"unexpected": private})
        + request_line(3, traceId="invalid")
    )
    report = collect_once(tmp_path, db)["cart-service"]
    assert report["inserted"] == 1
    assert report["rejected"] == 2
    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            """SELECT timestamp, http_method, level, route, status, duration_ms, trace_id, error_type
               FROM log_events"""
        ).fetchone()
        assert row == (
            "2026-11-29T04:23:11.000000017Z", "POST", "ERROR", "UNKNOWN", 503, 751,
            trace_id, "DB_CONNECTION_FAILURE",
        )
        assert private not in "\n".join(conn.iterdump())


def test_large_native_file_only_reads_appended_bytes_and_a_bounded_checkpoint(tmp_path, monkeypatch):
    log = tmp_path / "cart-service.log"
    db = tmp_path / "checkpoint.sqlite"
    log.write_bytes(b"".join(request_line(i) for i in range(2000)))
    collect_once(tmp_path, db)
    append(log, request_line(2000))
    original_open = Path.open
    bytes_read = 0

    class MeteredStream:
        def __init__(self, stream):
            self.stream = stream

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, *args):
            nonlocal bytes_read
            data = self.stream.read(*args)
            bytes_read += len(data)
            return data

        def readline(self, *args):
            nonlocal bytes_read
            data = self.stream.readline(*args)
            bytes_read += len(data)
            return data

    @contextmanager
    def open_metered(path, *args, **kwargs):
        with original_open(path, *args, **kwargs) as stream:
            yield MeteredStream(stream) if path == log else stream

    monkeypatch.setattr(Path, "open", open_metered)
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 1
    assert 0 < bytes_read < 8192


def test_incomplete_gzip_trailer_retries_without_blocking_other_services(tmp_path):
    db = tmp_path / "checkpoint.sqlite"
    archive = tmp_path / "cart-service.log.2026-11-29.0.gz"
    payload = gzip.compress(request_line(1) + request_line(2))
    archive.write_bytes(payload[:-4])
    (tmp_path / "payment-service.log").write_bytes(request_line(3, service="payment-service"))
    first = collect_once(tmp_path, db)
    assert first["cart-service"].get("error")
    assert first["payment-service"]["inserted"] == 1
    assert stored_events(db) == requests(3, service="payment-service")

    append(archive, payload[-4:])
    second = collect_once(tmp_path, db)
    assert second["cart-service"]["inserted"] == 2
    assert Counter(stored_events(db)) == Counter(requests(1, 2) + requests(3, service="payment-service"))


def test_empty_gzip_destination_does_not_claim_old_checkpoint(tmp_path):
    db = tmp_path / "events.sqlite"
    log = tmp_path / "cart-service.log"
    archive = tmp_path / "cart-service.log.1.gz"
    log.write_bytes(request_line(1))
    collect_once(tmp_path, db)
    archive.touch()
    assert collect_once(tmp_path, db)["cart-service"].get("error")
    append(log, request_line(2))
    archive.write_bytes(gzip.compress(log.read_bytes()))
    log.unlink()
    assert collect_once(tmp_path, db)["cart-service"]["inserted"] == 1
    assert Counter(stored_events(db)) == Counter(requests(1, 2))


def test_collector_refuses_to_initialize_its_database_in_an_empty_input_file(tmp_path):
    log = tmp_path / "order-service.log"
    log.touch()
    with pytest.raises(ValueError, match="separate"):
        collect_once(tmp_path, log)
    assert log.read_bytes() == b""


def test_long_unterminated_line_is_only_rejected_when_its_newline_arrives(tmp_path):
    db = tmp_path / "checkpoint.sqlite"
    log = tmp_path / "cart-service.log"
    # This would otherwise be valid JSON; its serialized line exceeds the reader limit.
    huge = request_line(1, message="x" * 350_000)
    log.write_bytes(huge[:-1])
    assert collect_once(tmp_path, db)["cart-service"]["rejected"] == 0
    append(log, b"\n" + request_line(2))
    report = collect_once(tmp_path, db)["cart-service"]
    assert report["rejected"] == report["inserted"] == 1
    assert collect_once(tmp_path, db)["cart-service"]["rejected"] == 0
    assert stored_events(db) == requests(2)


def test_nested_service_mount_recovers_archived_tail_after_active_file_rewrite(tmp_path):
    folder = tmp_path / "cart-service"
    folder.mkdir()
    db = tmp_path / "checkpoint.sqlite"
    active = folder / "cart-service.log"
    active.write_bytes(request_line(1) + request_line(2))
    collect_once(tmp_path, db)
    append(active, request_line(3))
    archive = folder / "cart-service.log.2026-11-29.0.gz"
    with gzip.open(archive, "wb") as out:
        out.write(active.read_bytes())

    # Keep the OS file identity but discard the old committed prefix. The gzip
    # still holds the unread tail, while the rewritten active file starts at zero.
    active.write_bytes(request_line(4))
    report = collect_once(tmp_path, db)["cart-service"]
    assert report["discontinuities"] == 1
    assert report["inserted"] == 2
    collect_once(tmp_path, db)
    assert Counter(stored_events(db)) == Counter(requests(1, 2, 3, 4))
