"""Evaluate the five fixed rules against Phase 3.3 measured and missing values."""
import math

import pytest

from availability_rule import AvailabilityState
from feature_capture import utc
from feature_window import build_feature_window
from test_feature_window import SERVICE, T, source
from window_rules import RULES, evaluate_window, observed_value


UP, ERRORS, P95, CPU, HEAP = RULES


def window(offset=0, *, query_delay=0, source_delay=0, family_delays=None, requests=50, history=(), **overrides):
    t = T + offset
    data = source(t, requests)
    data["raw"].update(overrides)
    data["source_times"]["http_5xx"] = data["source_times"]["http_count"][:]
    data["scrapes"] = [[stamp, data["raw"]["availability"]] for stamp, _ in data["scrapes"]]
    for family, stamps in data["source_times"].items():
        delay = (family_delays or {}).get(family, source_delay)
        stamps[:] = [stamp - delay for stamp in stamps]
    row = build_feature_window(SERVICE, t, data, history=history, fill="previous")
    row["queryUtc"] = utc(t + query_delay)
    return row


@pytest.mark.parametrize("rule", [ERRORS, P95, CPU, HEAP], ids=lambda r: r.code)
def test_confirmed_entry_dead_band_and_confirmed_recovery(rule):
    state = AvailabilityState()
    end = rule.config.trigger_seconds
    for offset in range(0, end + 1, 15):
        row = window(offset, **{rule.feature: rule.upper}, error_count_estimate=5)
        result = evaluate_window(rule, state, row)
        assert result.opened == (offset == end)
        assert result.raw_score == 1
        assert result.eligible_score == int(result.opened)
        state = result.state
    assert observed_value(rule, row) == rule.upper
    halfway = (rule.recovery_threshold + rule.threshold) / 2
    for offset, value, expected in [(15, halfway, "FIRING"), (30, rule.recovery_threshold, "RECOVERING"),
                                    (45, rule.threshold, "FIRING")]:
        result = evaluate_window(rule, state, window(end + offset, **{rule.feature: value}))
        assert result.state.phase == expected and not result.opened and not result.recovered
        assert result.eligible_score == 0
        state = result.state
    for offset in range(0, rule.config.recovery_seconds + 1, 15):
        result = evaluate_window(rule, state, window(end + 60 + offset, **{rule.feature: rule.recovery_threshold}))
        assert result.recovered == (offset == rule.config.recovery_seconds)
        state = result.state
    assert state.phase == "NORMAL"


@pytest.mark.parametrize("rule", [ERRORS, P95, CPU, HEAP], ids=lambda r: r.code)
def test_strict_threshold_and_unrounded_score(rule):
    at_threshold = window(**{rule.feature: rule.threshold}, error_count_estimate=3)
    decision = evaluate_window(rule, AvailabilityState(), at_threshold)
    assert decision.raw_score == 0.7 and decision.state.phase == "NORMAL"
    above = window(15, **{rule.feature: math.nextafter(rule.threshold, math.inf)}, error_count_estimate=3)
    pending = evaluate_window(rule, decision.state, above)
    assert pending.raw_score > 0.7 and pending.eligible_score == 0
    assert pending.state.phase == "PENDING"


@pytest.mark.parametrize(("requests", "reason"), [(49.999, "LOW_TRAFFIC"), (0, "NO_TRAFFIC")])
def test_low_traffic_gates_only_http_and_cannot_confirm_recovery(requests, reason):
    row = window(requests=requests, error_rate=0.1, p95_latency_seconds=2, cpu_usage=0.9, jvm_memory_ratio=0.9)
    assert not row["valid_core4"] and not row["normal_eligible"]
    recovering = AvailabilityState(phase="RECOVERING", since=T - 120)
    for rule in (ERRORS, P95):
        field = row["features"][rule.feature]
        field.update(display_value=0, fill_method="previous")
        result = evaluate_window(rule, recovering, row)
        assert result.state.phase == "FIRING" and result.state.since is None
        assert result.quality_reason == reason and result.raw_score is None and not result.recovered
    assert evaluate_window(UP, AvailabilityState(), row).raw_score == 0
    for rule in (CPU, HEAP):
        assert evaluate_window(rule, AvailabilityState(), row).state.phase == "PENDING"
    down = window(15, requests=requests, availability=0, cpu_usage=1, jvm_memory_ratio=1)
    assert evaluate_window(UP, AvailabilityState(), down).state.phase == "PENDING"
    for rule in (CPU, HEAP):
        assert evaluate_window(rule, AvailabilityState(), down).quality_reason == "TARGET_DOWN"


def test_valid_request_denominator_and_entry_only_error_count_guard():
    row = window(error_rate=0.06, error_count_estimate=2.99, p95_latency_seconds=1.5)
    state = AvailabilityState()
    error_decision = evaluate_window(ERRORS, state, row)
    assert error_decision.raw_score > 0.7 and error_decision.state.phase == "NORMAL"
    assert evaluate_window(P95, state, row).state.phase == "PENDING"
    row["features"]["error_count_estimate"].update(value=None, is_missing=True, missing_reason="MISSING_SERIES")
    assert evaluate_window(ERRORS, state, row).quality_reason == "MISSING_SERIES"
    assert evaluate_window(P95, state, row).state.phase == "PENDING"
    # A healthy ratio can confirm recovery without the entry-only count.
    row["features"]["error_rate"]["value"] = 0
    assert evaluate_window(ERRORS, AvailabilityState(phase="FIRING"), row).state.phase == "RECOVERING"
    row["features"]["request_count_estimate"].update(value=None, is_missing=True, missing_reason="DUPLICATE_SOURCE")
    for rule in (ERRORS, P95):
        assert evaluate_window(rule, state, row).quality_reason == "DUPLICATE_SOURCE"


def test_histogram_and_heap_quality_only_gate_their_own_rule():
    data = source(T)
    data["raw"].update(cpu_usage=0.95, p95_latency_seconds=2, jvm_memory_ratio=1)
    data["source_times"]["http_bucket"] = []
    data["source_times"]["heap_max"] = []
    row = build_feature_window(SERVICE, T, data)
    row["queryUtc"] = utc(T)
    state = AvailabilityState()
    assert evaluate_window(P95, state, row).quality_reason == "MISSING_SOURCE_HTTP_BUCKET"
    assert evaluate_window(HEAP, state, row).quality_reason == "MISSING_SOURCE_HEAP_MAX"
    assert evaluate_window(CPU, state, row).state.phase == "PENDING"
    assert evaluate_window(ERRORS, state, row).raw_score == 0


def test_source_and_recording_clocks_and_poll_interruption():
    row = window(0, query_delay=5, source_delay=5, cpu_usage=0.95, p95_latency_seconds=2)
    cpu = evaluate_window(CPU, AvailabilityState(), row)
    http = evaluate_window(P95, AvailabilityState(), row)
    assert cpu.state.since == T - 5 and http.state.since == T
    repeated = evaluate_window(CPU, cpu.state, window(15, source_delay=20, cpu_usage=0.95))
    assert repeated.quality_reason == "DUPLICATE_SAMPLE" and repeated.state.since == T - 5
    # Only 15s between recordings, but the next observation arrived too late.
    gap = evaluate_window(P95, http.state, window(15, query_delay=20, p95_latency_seconds=2))
    assert gap.quality_reason == "OBSERVATION_GAP" and gap.state.since == T + 15


@pytest.mark.parametrize(("rule", "initial", "value", "phase"),
                         [(CPU, "NORMAL", 0.9, "PENDING"), (HEAP, "FIRING", 0.7, "RECOVERING")])
def test_cached_gauge_in_derived_window_retains_streak_until_gap(rule, initial, value, phase):
    first_row = window(**{rule.feature: value})
    first = evaluate_window(rule, AvailabilityState(phase=initial), first_row).state
    for delay, reason in ((15, "DUPLICATE_SAMPLE"), (16, "OUT_OF_ORDER_SAMPLE")):
        row = window(15, source_delay=delay, history=[first_row], **{rule.feature: 1 - value})
        field = row["features"][rule.feature]
        assert field["missing_reasons"] == ["DUPLICATE_SOURCE"] and field["value"] is None
        assert field["display_value"] == value
        decision = evaluate_window(rule, first, row)
        assert decision.quality_reason == reason
        assert decision.state.phase == phase and decision.state.since == first.since
        assert decision.state.last_fresh_evaluation == T and decision.eligible_score is None
    too_late = window(30, source_delay=30, history=[first_row], **{rule.feature: value})
    interrupted = evaluate_window(rule, decision.state, too_late)
    assert interrupted.quality_reason == "OBSERVATION_GAP"
    assert interrupted.state.phase == initial and interrupted.state.since is None


def test_age_and_invalid_value_still_interrupt_cached_gauge():
    first_row = window(source_delay=35, cpu_usage=0.9)
    first = evaluate_window(CPU, AvailabilityState(), first_row).state
    # Same underlying timestamp is still valid at recording time, stale at query time.
    stale = window(5, query_delay=10, source_delay=40, history=[first_row], cpu_usage=0.9)
    assert stale["features"]["cpu_usage"]["missing_reasons"] == ["DUPLICATE_SOURCE"]
    decision = evaluate_window(CPU, first, stale)
    assert decision.quality_reason == "STALE_SAMPLE" and decision.state.phase == "NORMAL"
    invalid = window(5, source_delay=40, history=[first_row], cpu_usage=5)
    assert invalid["features"]["cpu_usage"]["missing_reasons"] == ["INVALID_VALUE", "DUPLICATE_SOURCE"]
    decision = evaluate_window(CPU, first, invalid)
    assert decision.quality_reason == "INVALID_VALUE" and decision.state.phase == "NORMAL"


@pytest.mark.parametrize("rule", [ERRORS, P95], ids=lambda r: r.code)
def test_new_batch_cannot_complete_pending_using_preceding_batches_http_source(rule):
    values = {rule.feature: rule.upper, "error_count_estimate": 5}
    state = AvailabilityState()
    for offset in (0, 15, 30, 45):
        state = evaluate_window(rule, state, window(offset, **values)).state
    assert state.phase == "PENDING"
    cached = window(60, source_delay=15, **values)
    assert cached["features"][rule.feature]["value"] == rule.upper  # new batch has no history
    result = evaluate_window(rule, state, cached)
    assert result.quality_reason == "DUPLICATE_SOURCE" and result.state.phase == "NORMAL"
    assert result.eligible_score is None and not result.opened
    fresh = evaluate_window(rule, state, window(60, **values))
    assert fresh.opened


def test_previous_batch_request_count_has_its_own_watermark():
    first = window(family_delays={"http_bucket": 15}, p95_latency_seconds=2)
    state = evaluate_window(P95, AvailabilityState(), first).state
    assert state.last_http_source_at == T - 15 and state.last_request_source_at == T
    cached_count = window(15, family_delays={"http_count": 15}, p95_latency_seconds=2)
    assert cached_count["features"][P95.feature]["source_time"] == T
    result = evaluate_window(P95, state, cached_count)
    assert result.quality_reason == "DUPLICATE_SOURCE" and result.state.phase == "NORMAL"


def test_new_http_window_after_interruption_needs_new_underlying_scrapes():
    interrupted = AvailabilityState(interrupted_at=T, last_evaluated_at=T)
    cached = evaluate_window(P95, interrupted, window(15, source_delay=15, p95_latency_seconds=2))
    assert cached.quality_reason == "SAMPLE_BEFORE_INTERRUPTION" and cached.state.interrupted_at == T
    # An ignored cache hit does not move the interruption watermark forward.
    fresh = evaluate_window(P95, cached.state, window(30, source_delay=15, p95_latency_seconds=2))
    assert fresh.state.phase == "PENDING" and fresh.state.since == T + 30
