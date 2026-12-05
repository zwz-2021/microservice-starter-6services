"""Cross the Prometheus/log feature boundary using known UTC evidence and real collection."""
import json
from datetime import datetime, timezone

import pytest

from availability_rule import AvailabilityState, evaluate_availability
from feature_window import build_feature_window
from log_collector import collect_once


SERVICE = "payment-service"
T = 1_790_000_000.125


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def source(t, requests=50):
    timestamps = [t - i * 15 for i in reversed(range(8))]
    raw = {"availability": 1, "request_rate": requests / 120, "errors_5xx_per_second": 0,
           "error_rate": 0, "avg_latency_seconds": 0.02, "p95_latency_seconds": 0.09,
           "cpu_usage": 0.3, "jvm_memory_ratio": 0.4, "request_count_estimate": requests,
           "error_count_estimate": 0}
    return {"raw": raw, "record_times": dict.fromkeys(raw, t), "missing_reasons": dict.fromkeys(raw),
            "scrapes": [[s, 1] for s in timestamps], "scrape_reason": None,
            "source_times": {family: timestamps[:] for family in
                             ("http_count", "http_sum", "http_bucket", "cpu", "heap_used", "heap_max")}}


def logs(t, service=SERVICE):
    return {"service.name": service, "window_start": utc(t - 120), "window_end": utc(t),
            "log_error_count": 0, "timeout_count": 0, "missing_reasons": [], "source_quality": []}


def test_core_order_estimates_and_source_times_use_recorded_window():
    row = build_feature_window(SERVICE, T, source(T), log_window=logs(T), normal_confirmed=True)
    assert row["if_core4"] == [50 / 120, 0.09, 0, 0.3]
    assert row["valid_core4"] and row["normal_eligible"]
    assert row["admission_reasons"] == []
    assert row["features"]["request_count_estimate"]["value"] == 50
    assert row["features"]["error_count_estimate"]["value"] == 0
    assert row["features"]["error_rate"]["source_time"] == T
    assert row["source_quality"]["scrape_coverage"] == 1
    assert row["source_quality"]["span_seconds"] == 105
    assert row["source_quality"]["max_gap_seconds"] == 15
    assert row["log_window"] == logs(T)
    assert row["availability_input"] == {"sample_at": T, "up": 1, "quality_reason": None}
    assert json.loads(json.dumps(row, allow_nan=False)) == row


@pytest.mark.parametrize(("requests", "reason"), [(49.999, "LOW_TRAFFIC"), (0, "NO_TRAFFIC")])
def test_low_traffic_preserves_measurements_and_independent_cpu_and_up(requests, reason):
    row = build_feature_window(SERVICE, T, source(T, requests), log_window=logs(T), normal_confirmed=True)
    p95 = row["features"]["p95_latency_seconds"]
    assert p95["raw_value"] == 0.09 and p95["value"] is None and reason in p95["missing_reasons"]
    assert row["features"]["cpu_usage"]["value"] == 0.3
    assert row["features"]["request_count_estimate"]["value"] == requests
    assert row["availability_input"]["up"] == 1
    assert not row["normal_eligible"] and not row["valid_core4"] and row["if_core4"] is None


def test_coverage_checks_succeeded_scrapes_span_and_gaps_not_just_count():
    data = source(T)
    data["scrapes"][2][1] = 0
    row = build_feature_window(SERVICE, T, data, log_window=logs(T), normal_confirmed=True)
    assert row["source_quality"]["scrape_coverage"] == 7 / 8
    assert row["valid_core4"] and "SCRAPE_FAILURE_IN_WINDOW" in row["admission_reasons"]
    data["scrapes"][3][1] = 0
    sparse = build_feature_window(SERVICE, T, data)
    assert sparse["source_quality"]["scrape_coverage"] == 6 / 8
    assert sparse["source_quality"]["max_gap_seconds"] == 45
    assert sparse["features"]["request_rate"]["missing_reason"] == "INSUFFICIENT_SCRAPE_COVERAGE"
    assert sparse["features"]["cpu_usage"]["value"] == 0.3
    data["scrapes"] = [[T - i, 1] for i in reversed(range(8))]
    burst = build_feature_window(SERVICE, T, data)
    assert burst["source_quality"]["scrape_coverage"] == 1
    assert not burst["source_quality"]["window_ready"]


def test_field_times_ranges_and_underlying_series_fail_independently():
    data = source(T)
    data["record_times"]["avg_latency_seconds"] = T - 15
    data["source_times"]["cpu"] = [T - 46]
    data["source_times"]["http_bucket"] = []
    data["raw"]["jvm_memory_ratio"] = 1.1
    data["raw"]["error_rate"] = 0.05
    row = build_feature_window(SERVICE, T, data)
    fields = row["features"]
    assert fields["avg_latency_seconds"]["raw_value"] == 0.02
    assert "RECORD_TIME_MISMATCH" in fields["avg_latency_seconds"]["missing_reasons"]
    assert fields["cpu_usage"]["source_time"] == T - 46
    assert fields["cpu_usage"]["missing_reason"] == "STALE_SOURCE_CPU"
    assert fields["p95_latency_seconds"]["missing_reason"] == "MISSING_SOURCE_HTTP_BUCKET"
    assert fields["jvm_memory_ratio"]["missing_reason"] == "INVALID_VALUE"
    assert fields["error_rate"]["missing_reason"] == "MISSING_SOURCE_HTTP_5XX"
    assert fields["request_rate"]["value"] == 50 / 120
    assert fields["error_count_estimate"]["value"] == 0


def test_actual_log_query_replay_and_rejection_of_wrong_support(tmp_path):
    log = tmp_path / f"{SERVICE}.log"
    log.touch()
    db = tmp_path / "events.sqlite"
    for i in reversed(range(1, 9)):
        collect_once(tmp_path, db, observed_at=utc(T - 15 * i))
    event = {"timestamp": utc(T), "service": SERVICE, "level": "WARN", "traceId": None,
             "errorType": "TIMEOUT", "message": "downstream timeout"}
    log.write_text(json.dumps(event) + "\n", encoding="utf-8")
    collect_once(tmp_path, db, observed_at=utc(T))
    row = build_feature_window(SERVICE, T, source(T), log_db=db, normal_confirmed=True)
    assert row["log_window"]["window_end"] == row["window_end"]
    assert len(row["log_window"]["source_quality"]) == 9
    assert all(row["features"][name]["value"] == 1 for name in ("log_error_count", "timeout_count"))
    assert row["valid_core4"] and not row["normal_eligible"]
    assert row["admission_reasons"] == ["OBSERVED_LOG_ERRORS"]
    replay = build_feature_window(SERVICE, T, source(T), log_window=row["log_window"], normal_confirmed=True)
    assert replay == row
    with pytest.raises(ValueError, match="Log window"):
        build_feature_window(SERVICE, T + 15, source(T + 15), log_window=row["log_window"])
    with pytest.raises(ValueError, match="Log window"):
        build_feature_window("cart-service", T, source(T), log_window=row["log_window"])


@pytest.mark.parametrize(("mode", "expected"), [("previous", 0.6), ("window_mean", 0.4)])
def test_imputation_uses_only_past_observed_values_and_never_qualifies_a_sample(mode, expected):
    history = []
    for service, time, cpu in [(SERVICE, T - 120, 0.9), ("cart-service", T - 60, 0.8),
                               (SERVICE, T - 45, 0.2), (SERVICE, T - 30, 0.6), (SERVICE, T + 15, 0.9)]:
        data = source(time)
        data["raw"]["cpu_usage"] = cpu
        history.append(build_feature_window(service, time, data, log_window=logs(time, service)))
    for t in (T - 15, T):
        missing = source(t)
        missing["raw"]["cpu_usage"] = None
        missing["missing_reasons"]["cpu_usage"] = "MISSING_SERIES"
        row = build_feature_window(SERVICE, t, missing, log_window=logs(t), history=history,
                                   fill=mode, normal_confirmed=True)
        history.append(row)
    cpu = row["features"]["cpu_usage"]
    assert cpu["display_value"] == pytest.approx(expected)
    assert cpu["fill_method"] == mode and cpu["is_missing"] and cpu["raw_value"] is cpu["value"] is None
    assert cpu["fill_source_times"] == ([T - 30] if mode == "previous" else [T - 45, T - 30])
    assert row["if_core4"] is None and not row["normal_eligible"]


def test_filled_availability_cannot_open_or_recover_an_alert():
    for previous_up, initial_phase in [(0, "PENDING"), (1, "RECOVERING")]:
        state = AvailabilityState(phase=initial_phase, since=T - 45, last_sample_at=T - 15,
                                  last_evaluated_at=T - 15, last_fresh_evaluation=T - 15)
        prev = source(T - 15)
        prev["raw"]["availability"] = previous_up
        prev["scrapes"][-1][1] = previous_up
        history = [build_feature_window(SERVICE, T - 15, prev)]
        absent = source(T)
        absent["scrapes"] = []
        absent["scrape_reason"] = "TARGET_MISSING"
        row = build_feature_window(SERVICE, T, absent, history=history, fill="previous")
        assert row["features"]["availability"]["display_value"] == previous_up
        assert row["availability_input"]["up"] is None
        decision = evaluate_availability(state, evaluated_at=T, **row["availability_input"])
        assert not decision.opened and not decision.recovered and decision.eligible_score is None
        assert decision.state.phase == ("NORMAL" if previous_up == 0 else "FIRING")


def test_previous_gauge_scrape_and_unconfirmed_or_missing_logs_cannot_enter_training(tmp_path):
    prior = build_feature_window(SERVICE, T - 15, source(T - 15))
    data = source(T)
    data["source_times"]["cpu"] = [T - 15]
    row = build_feature_window(SERVICE, T, data, history=[prior], normal_confirmed=True)
    assert row["features"]["cpu_usage"]["missing_reason"] == "DUPLICATE_SOURCE"
    assert not row["valid_core4"] and not row["normal_eligible"]
    unlabeled = build_feature_window(SERVICE, T, source(T), log_window=logs(T))
    assert unlabeled["valid_core4"] and "NORMAL_NOT_CONFIRMED" in unlabeled["admission_reasons"]
    missing = build_feature_window(SERVICE, T, source(T), log_db=tmp_path / "missing.sqlite", normal_confirmed=True)
    assert missing["admission_reasons"] == ["LOG_QUALITY_UNKNOWN"]
    assert missing["log_window"]["missing_reasons"] == ["LOG_QUERY_FAILED"]
    assert build_feature_window(SERVICE, T, source(T), log_window=missing["log_window"],
                                normal_confirmed=True) == missing
