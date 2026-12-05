"""Apply the Phase 3.4 rules to observed fields in a Phase 3.3 service window."""
from dataclasses import dataclass, replace
import math

from availability_rule import AvailabilityConfig, evaluate_availability, evaluate_condition
from feature_capture import unix
from feature_window import MIN_REQUESTS


@dataclass(frozen=True)
class Rule:
    code: str
    feature: str
    threshold: float
    recovery_threshold: float
    upper: float | None
    config: AvailabilityConfig
    version: int = 1


RULES = (
    Rule("TARGET_SCRAPE_FAILED", "availability", 0, 1, None, AvailabilityConfig()),
    Rule("HTTP_5XX_HIGH", "error_rate", 0.05, 0.02, 0.20, AvailabilityConfig(60, 120)),
    Rule("HTTP_P95_HIGH", "p95_latency_seconds", 1.0, 0.70, 3.0, AvailabilityConfig(60, 120)),
    Rule("PROCESS_CPU_HIGH", "cpu_usage", 0.85, 0.70, 0.95, AvailabilityConfig(120, 120)),
    Rule("JVM_HEAP_HIGH", "jvm_memory_ratio", 0.85, 0.75, 0.95, AvailabilityConfig(180, 180)),
)
HTTP_FEATURES = ("error_rate", "p95_latency_seconds")
MIN_5XX_COUNT = 3


def _observation(row, name):
    field = row["features"][name]
    value = field["value"]
    if field["is_missing"] or value is None:
        return None, field["missing_reason"] or "MISSING_SAMPLE"
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return None, "INVALID_VALUE"
    if name in ("error_rate", "cpu_usage", "jvm_memory_ratio") and value > 1:
        return None, "INVALID_VALUE"
    return value, None


def _http_input(row, name, watermark, interrupted_at):
    """A later recording can still reuse a scrape seen in an earlier batch."""
    value, reason = _observation(row, name)
    if reason:
        return None, reason, watermark
    source_at = row["features"][name]["source_time"]
    if type(source_at) not in (int, float) or not math.isfinite(source_at):
        return None, "INVALID_SAMPLE_TIME", watermark
    if interrupted_at is not None and source_at <= interrupted_at:
        return None, "SAMPLE_BEFORE_INTERRUPTION", watermark
    if watermark is not None and source_at <= watermark:
        return None, "DUPLICATE_SOURCE", watermark
    return value, None, source_at


def observed_value(rule, row):
    """Value to retain for an opening or recovery confirmed by evaluate_window."""
    if rule.feature == "availability":
        return row["availability_input"]["up"]
    return _observation(row, rule.feature)[0]


def _score(rule, value):
    if value <= rule.recovery_threshold:
        return 0.0
    if value <= rule.threshold:
        return 0.7 * ((value - rule.recovery_threshold) / (rule.threshold - rule.recovery_threshold))
    fraction = min(1.0, (value - rule.threshold) / (rule.upper - rule.threshold))
    # Immediately above T, interpolation can round back to 0.7 in binary64.
    return max(math.nextafter(0.7, 1.0), 0.7 + 0.3 * fraction)


def evaluate_window(rule, state, row):
    """Evaluate by query time, using recording times for HTTP and scrape times for gauges."""
    evaluated_at = unix(row["queryUtc"])
    if rule.feature == "availability":
        return evaluate_availability(state, evaluated_at=evaluated_at, config=rule.config,
                                     **row["availability_input"])

    field = row["features"][rule.feature]
    sample_at = field["source_time"]
    if rule.feature in HTTP_FEATURES:
        sample_at = field["record_time"]
        value, reason, source_at = _http_input(row, rule.feature, state.last_http_source_at, state.interrupted_at)
        requests, count_reason, request_at = _http_input(row, "request_count_estimate",
                                                        state.last_request_source_at, state.interrupted_at)
        if ((state.last_evaluated_at is None or evaluated_at > state.last_evaluated_at)
                and (state.last_sample_at is None or row["evaluation_time"] > state.last_sample_at)):
            state = replace(state, last_http_source_at=source_at, last_request_source_at=request_at)
        if reason is None:
            if count_reason:
                reason = count_reason
            elif requests < MIN_REQUESTS:
                reason = "NO_TRAFFIC" if requests == 0 else "LOW_TRAFFIC"
    else:
        value, reason = _observation(row, rule.feature)

    trigger = reason is None and value > rule.threshold
    if trigger and rule.feature == "error_rate":
        # This guard applies only to entry. A healthy ratio with enough
        # traffic can prove recovery even if the separate error count is zero.
        errors, reason = _observation(row, "error_count_estimate")
        trigger = reason is None and errors >= MIN_5XX_COUNT
    return evaluate_condition(
        state, evaluated_at=evaluated_at, sample_at=sample_at, config=rule.config,
        trigger=trigger, recovery=reason is None and value <= rule.recovery_threshold,
        raw_score=_score(rule, value) if reason is None else None, quality_reason=reason,
    )
