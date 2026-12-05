"""Exercise event-time counts against the on-disk collector and its poll history."""
import gzip
import json

import pytest

from log_collector import collect_once
from log_window import read_log_window
from metrics_snapshot import SERVICES


CART = "cart-service"


def utc(seconds):
    return f"2026-11-29T04:00:{seconds}Z"


def poll(root, seconds):
    return collect_once(root, root / "events.sqlite", observed_at=utc(seconds))


def window(root, start, end, service=CART):
    return read_log_window(root / "events.sqlite", service, utc(start), utc(end))


def counts(result):
    return result["log_error_count"], result["timeout_count"]


def append_event(root, timestamp, error_type, *, service=CART, level="WARN", route=None, status=None):
    record = {
        "timestamp": timestamp, "service": service, "level": level, "traceId": None,
        "errorType": error_type, "message": "application event",
    }
    if route is not None:
        record.update(message="http_request", requestId=None, method="GET",
                      route=route, status=status, durationMs=3)
    with (root / f"{service}.log").open("ab") as stream:
        stream.write(json.dumps(record).encode("utf-8") + b"\n")


def test_nanosecond_boundaries_are_left_open_right_closed_in_utc(tmp_path):
    (tmp_path / f"{CART}.log").touch()
    for seconds in ("00", "10", "20"):
        poll(tmp_path, seconds)
    for seconds, error_type in (
        ("09.999999999", "DB_CONNECTION_FAILURE"), ("10", "DB_CONNECTION_FAILURE"),
        ("10.000000001", "HTTP_5XX"), ("19.999999999", "HTTP_5XX"),
        ("20.000000001", "TIMEOUT"),
    ):
        append_event(tmp_path, utc(seconds), error_type)
    append_event(tmp_path, "2026-11-29T12:00:20+08:00", "TIMEOUT")
    poll(tmp_path, "30")

    assert counts(window(tmp_path, "00", "10")) == (2, 0)
    middle = read_log_window(tmp_path / "events.sqlite", CART,
                             "2026-11-28T23:00:10-05:00", utc("20"))
    assert middle["window_start"] == utc("10.000000000")
    assert middle["window_end"] == utc("20.000000000")
    assert counts(middle) == (3, 1)
    assert counts(window(tmp_path, "20", "30")) == (1, 1)


@pytest.mark.parametrize(("error_type", "level", "route", "status", "expected"), [
    ("TIMEOUT", "WARN", None, None, (1, 1)),   # Order may return 202 to its caller.
    ("DB_CONNECTION_FAILURE", "WARN", None, None, (1, 0)),
    ("HTTP_5XX", "WARN", None, None, (1, 0)),
    ("TIMEOUT", "ERROR", "/api/cart", 504, (1, 1)),
    (None, "ERROR", "/api/cart", 503, (1, 0)),
    ("OTHER", "ERROR", None, None, (1, 0)),
    (None, "ERROR", None, None, (1, 0)),
    ("OTHER", "WARN", None, None, (0, 0)),
    ("AUTH_FAILURE", "WARN", "/api/cart", 401, (0, 0)),
    ("INVENTORY_CONFLICT", "WARN", "/api/cart", 409, (0, 0)),
    ("OTHER", "WARN", "/api/cart", 400, (0, 0)),
    (None, "INFO", "/api/cart", 200, (0, 0)),
])
def test_error_categories(tmp_path, error_type, level, route, status, expected):
    (tmp_path / f"{CART}.log").touch()
    poll(tmp_path, "00")
    append_event(tmp_path, utc("05"), error_type, level=level, route=route, status=status)
    poll(tmp_path, "10")
    result = window(tmp_path, "00", "10")
    assert result["missing_reasons"] == []
    assert counts(result) == expected


def test_probe_errors_excluded_with_background_and_business_errors_retained(tmp_path):
    (tmp_path / f"{CART}.log").touch()
    poll(tmp_path, "00")
    for route in ("/actuator", "/actuator/health", "/actuator/prometheus", "/actuator/health/readiness"):
        append_event(tmp_path, utc("01"), "TIMEOUT", route=route, status=504)
    append_event(tmp_path, utc("02"), "TIMEOUT")
    append_event(tmp_path, utc("03"), "DB_CONNECTION_FAILURE", route="/api/cart", status=503)
    append_event(tmp_path, utc("03"), None, route="/actuatorish", status=500)
    report = poll(tmp_path, "10")
    assert report[CART]["inserted"] == 7
    assert counts(window(tmp_path, "00", "10")) == (3, 1)


def test_all_six_sources_and_counts_are_isolated_including_idle_zero(tmp_path):
    for service in SERVICES:
        (tmp_path / f"{service}.log").touch()
    poll(tmp_path, "00")
    for number, service in enumerate(SERVICES):
        for _ in range(number):
            append_event(tmp_path, utc("15"), "TIMEOUT", service=service)
    poll(tmp_path, "30")
    for number, service in enumerate(SERVICES):
        result = window(tmp_path, "00", "30", service)
        assert counts(result) == (number, number)
        assert result["missing_reasons"] == []


def test_missing_round_remains_visible_after_source_returns(tmp_path):
    active = tmp_path / f"{CART}.log"
    active.touch()
    poll(tmp_path, "00")
    append_event(tmp_path, utc("02"), "TIMEOUT")
    active.rename(tmp_path / f"{CART}.log.1")
    missing = poll(tmp_path, "10")
    assert missing[CART]["inserted"] == 1  # Archive still readable while the active file is missing.
    assert missing[CART]["missing"]
    active.touch()
    poll(tmp_path, "20")
    poll(tmp_path, "30")
    historical = window(tmp_path, "00", "20")
    assert counts(historical) == (None, None)
    assert "source_missing" in historical["missing_reasons"]
    assert [bool(row["missing"]) for row in historical["source_quality"]] == [False, True, False]
    assert counts(window(tmp_path, "20", "30")) == (0, 0)


def test_late_events_revise_only_their_event_window_and_rescan_is_idempotent(tmp_path):
    (tmp_path / f"{CART}.log").touch()
    poll(tmp_path, "00")
    poll(tmp_path, "10")
    append_event(tmp_path, utc("15"), "DB_CONNECTION_FAILURE")
    poll(tmp_path, "20")
    assert counts(window(tmp_path, "00", "10")) == (0, 0)
    later_window = window(tmp_path, "10", "20")
    assert counts(later_window) == (1, 0)

    append_event(tmp_path, utc("05"), "TIMEOUT")
    assert poll(tmp_path, "30")[CART]["inserted"] == 1
    revised_window = window(tmp_path, "00", "10")
    assert counts(revised_window) == (1, 1)
    assert window(tmp_path, "10", "20") == later_window
    assert poll(tmp_path, "40")[CART]["inserted"] == 0
    assert window(tmp_path, "00", "10") == revised_window
    assert window(tmp_path, "10", "20") == later_window


@pytest.mark.parametrize(("observations", "start", "end", "reason"), [
    (("10", "20"), "05", "15", "unobserved_start"),
    (("00", "10"), "05", "15", "unobserved_end"),
    (("00", "30.000000001"), "05", "15", "collection_gap"),
])
def test_absent_or_stale_quality_cannot_certify_zero(tmp_path, observations, start, end, reason):
    (tmp_path / f"{CART}.log").touch()
    for observation in observations:
        poll(tmp_path, observation)
    result = window(tmp_path, start, end)
    assert counts(result) == (None, None)
    assert result["missing_reasons"] == [reason]


def test_rejected_lines_and_rolled_back_read_are_reported_on_their_own_rounds(tmp_path):
    active = tmp_path / f"{CART}.log"
    active.touch()
    poll(tmp_path, "00")
    active.write_bytes(b"invalid JSON\n")
    append_event(tmp_path, utc("04"), "TIMEOUT")
    poll(tmp_path, "05")
    # A gzip writer published the archive before finishing its trailer.
    archive = tmp_path / f"{CART}.log.1.gz"
    archive.write_bytes(gzip.compress(b"")[:-3])
    poll(tmp_path, "10")
    archive.unlink()
    poll(tmp_path, "20")

    result = window(tmp_path, "00", "20")
    assert counts(result) == (None, None)
    assert set(result["missing_reasons"]) == {"rejected_lines", "source_read_error"}
    initial, rejected, failed, recovered = result["source_quality"]
    assert initial["rejected"] == recovered["rejected"] == 0
    assert rejected["rejected"] == rejected["inserted"] == 1
    assert failed["error"] and failed["inserted"] == 0
    assert recovered["error"] is None
