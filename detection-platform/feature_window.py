"""Align one service's recorded features, source evidence and log counts for Phase 3.3."""
from datetime import datetime, timezone
import math
import sqlite3
from statistics import fmean

from feature_source import COUNT_RATES, WINDOW_SECONDS
from log_record import normalize_timestamp
from log_window import read_log_window
from metrics_snapshot import RULE_FIELDS, SERVICES


CORE_FIELDS = ("request_rate", "p95_latency_seconds", "error_rate", "cpu_usage")
EXPECTED_SCRAPES = WINDOW_SECONDS // 15
MIN_COVERAGE = 0.8
MIN_SPAN = 90
MAX_GAP = 30
MAX_AGE = 45
MIN_REQUESTS = 50
HTTP_SOURCES = {
    "request_rate": ("http_count",), "request_count_estimate": ("http_count",),
    "errors_5xx_per_second": ("http_count",), "error_count_estimate": ("http_count",),
    "error_rate": ("http_count",), "avg_latency_seconds": ("http_count", "http_sum"),
    "p95_latency_seconds": ("http_count", "http_bucket"),
}
GAUGE_SOURCES = {"cpu_usage": ("cpu",), "jvm_memory_ratio": ("heap_used", "heap_max")}
LOG_FIELDS = ("log_error_count", "timeout_count")


def _utc(seconds):
    return normalize_timestamp(datetime.fromtimestamp(seconds, timezone.utc).isoformat())


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _coverage(times, start, end):
    gaps = [right - left for left, right in zip([start, *times], [*times, end])]
    ratio = min(1.0, len(times) / EXPECTED_SCRAPES)
    span = times[-1] - times[0] if times else 0
    return {"sample_count": len(times), "coverage": ratio, "span_seconds": span,
            "max_gap_seconds": max(gaps),
            "ready": ratio >= MIN_COVERAGE and span >= MIN_SPAN and max(gaps) <= MAX_GAP}


def _source_evidence(source, start, end):
    # feature_source validated the single target, monotonic timestamps and binary up values.
    scrapes = [[at, up] for at, up in source["scrapes"] if start < at <= end]
    measured = [at for at, up in scrapes if up == 1]
    coverage = _coverage(measured, start, end)
    sample_at, up = scrapes[-1] if scrapes else (None, None)
    reason = source["scrape_reason"]
    if not reason and sample_at is None:
        reason = "TARGET_MISSING"
    if not reason and end - sample_at > MAX_AGE:
        reason = "STALE_SAMPLE"
    availability = {"sample_at": sample_at, "up": up if reason is None else None, "quality_reason": reason}
    times = {key: [stamp for stamp in stamps if start < stamp <= end]
             for key, stamps in source["source_times"].items()}
    quality = {"scrapes": scrapes, "scrape_reason": source["scrape_reason"],
               "expected_scrapes": EXPECTED_SCRAPES, "successful_scrapes": len(measured),
               "scrape_coverage": coverage["coverage"], "span_seconds": coverage["span_seconds"],
               "max_gap_seconds": coverage["max_gap_seconds"], "window_ready": coverage["ready"],
               "source_times": times}
    return availability, quality


def _field(raw, record_time, source_time, reasons):
    reasons = list(dict.fromkeys(reasons))
    value = None if reasons else raw
    return {"raw_value": raw if _finite(raw) else None, "record_time": record_time,
            "source_time": source_time, "value": value, "is_missing": bool(reasons),
            "missing_reason": reasons[0] if reasons else None, "missing_reasons": reasons,
            "display_value": value, "fill_method": None, "fill_source_times": []}


def _metrics(source, t, availability, quality, history):
    fields = {}
    for name in (*RULE_FIELDS.values(), *COUNT_RATES):
        raw, recorded = source["raw"][name], source["record_times"][name]
        reasons = []
        if reason := source["missing_reasons"].get(name):
            reasons.append(reason)
        if recorded is not None and recorded != t:
            reasons.append("RECORD_TIME_MISMATCH")
        if not _finite(raw) or recorded is None:
            if not reasons:
                reasons.append("MISSING_SERIES" if raw is None else "INVALID_VALUE")
        elif (raw < 0 or (name in ("error_rate", "cpu_usage", "jvm_memory_ratio") and raw > 1)
              or (name == "availability" and raw not in (0, 1))):
            reasons.append("INVALID_VALUE")
        if reason := availability["quality_reason"]:
            reasons.append(reason)
        if name == "availability" and availability["up"] is not None and raw != availability["up"]:
            reasons.append("AVAILABILITY_MISMATCH")
        if name != "availability":
            if fields["availability"]["value"] is None:
                reasons.append("AVAILABILITY_UNKNOWN")
            elif availability["up"] != 1:
                reasons.append("TARGET_DOWN")

        source_at = availability["sample_at"]
        if name != "availability":
            families = HTTP_SOURCES.get(name, GAUGE_SOURCES.get(name, ()))
            if name in HTTP_SOURCES and not quality["window_ready"]:
                reasons.append("INSUFFICIENT_SCRAPE_COVERAGE")
            if name in ("error_rate", "error_count_estimate", "errors_5xx_per_second"):
                # A missing 5xx series contributes zero only through the recorded
                # healthy request-rate fallback. Positive rates need counter evidence.
                if (_finite(raw) and raw > 0) or quality["source_times"].get("http_5xx"):
                    families += ("http_5xx",)
            stamps = []
            for family in families:
                times = quality["source_times"].get(family, [])
                if not times:
                    reasons.append("MISSING_SOURCE_" + family.upper())
                    continue
                stamps.append(times[-1])
                if t - times[-1] > MAX_AGE:
                    reasons.append("STALE_SOURCE_" + family.upper())
                if family in ("http_count", "http_sum", "http_bucket"):
                    if not _coverage(times, t - WINDOW_SECONDS, t)["ready"]:
                        reasons.append("INSUFFICIENT_" + family.upper() + "_COVERAGE")
            source_at = min(stamps) if len(stamps) == len(families) else None

        if name in ("error_rate", "avg_latency_seconds", "p95_latency_seconds"):
            estimate = source["raw"]["request_count_estimate"]
            if (not _finite(estimate) or source["missing_reasons"]["request_count_estimate"]
                    or source["record_times"]["request_count_estimate"] != t):
                reasons.append("REQUEST_COUNT_UNKNOWN")
            elif estimate < MIN_REQUESTS:
                reasons.append("NO_TRAFFIC" if estimate == 0 else "LOW_TRAFFIC")
        if source_at is not None and any(
            row["features"][name]["value"] is not None and row["features"][name]["source_time"] >= source_at
            for row in history
        ):
            reasons.append("DUPLICATE_SOURCE")
        fields[name] = _field(raw, recorded, source_at, reasons)
    return fields


def _aligned_logs(service, start, end, log_db, log_window):
    if log_db is not None and log_window is not None:
        raise ValueError("Supply a log database or an archived log window")
    reason = "LOG_SOURCE_UNAVAILABLE"
    if log_db is not None:
        try:
            log_window = read_log_window(log_db, service, start, end)
        except (sqlite3.Error, OSError, ValueError):
            reason = "LOG_QUERY_FAILED"
    if log_window is None:
        log_window = {"service.name": service, "window_start": start, "window_end": end,
                      "log_error_count": None, "timeout_count": None, "source_quality": [],
                      "missing_reasons": [reason]}
    if (log_window["service.name"] != service or normalize_timestamp(log_window["window_start"]) != start
            or normalize_timestamp(log_window["window_end"]) != end):
        raise ValueError("Log window does not match service and recording time")
    return log_window, log_window["missing_reasons"]


def _fill(fields, history, method):
    if method == "none":
        return
    for name, field in fields.items():
        if not field["is_missing"]:
            continue
        observations = [(row["evaluation_time"], row["features"][name]["value"]) for row in history
                        if row["features"][name]["value"] is not None]
        if not observations:
            continue
        if method == "previous":
            observations = observations[-1:]
        field["display_value"] = fmean(value for _, value in observations)
        field["fill_method"] = method
        field["fill_source_times"] = [stamp for stamp, _ in observations]


def build_feature_window(service, t, source, *, log_db=None, log_window=None, history=(),
                         fill="none", normal_confirmed=False):
    """Build observed features and optional display values at the actual recording time.

    history contains earlier constructed rows from the current run. normal_confirmed
    is supplied by the batch labeler for the full 120-second support interval.
    """
    if service not in SERVICES or not _finite(t):
        raise ValueError("Expected a known service and finite Unix recording time")
    if fill not in ("none", "previous", "window_mean") or type(normal_confirmed) is not bool:
        raise ValueError("Invalid fill policy or normal label")
    start = t - WINDOW_SECONDS
    history = sorted((row for row in history if row["service.name"] == service
                      and start < row["evaluation_time"] < t), key=lambda row: row["evaluation_time"])
    if len({row["evaluation_time"] for row in history}) != len(history):
        raise ValueError("Duplicate service window in run history")
    start_utc, end_utc = _utc(start), _utc(t)
    availability, quality = _source_evidence(source, start, t)
    fields = _metrics(source, t, availability, quality, history)
    log_window, reasons = _aligned_logs(service, start_utc, end_utc, log_db, log_window)
    for name in LOG_FIELDS:
        raw = log_window[name]
        problems = list(reasons)
        if (type(raw) is not int or raw < 0) and not problems:
            problems.append("INVALID_LOG_COUNT")
        fields[name] = _field(raw, t, t, problems)
    _fill(fields, history, fill)
    vector = [fields[name]["value"] for name in CORE_FIELDS]
    valid_core4 = all(value is not None for value in vector)
    admission = []
    if not normal_confirmed:
        admission.append("NORMAL_NOT_CONFIRMED")
    if not valid_core4:
        admission.append("CORE_FEATURES_UNAVAILABLE")
    if any(up == 0 for _, up in quality["scrapes"]):
        admission.append("SCRAPE_FAILURE_IN_WINDOW")
    if fields["error_rate"]["value"] is not None and fields["error_rate"]["value"] > 0:
        admission.append("OBSERVED_HTTP_ERRORS")
    if any(fields[name]["is_missing"] for name in LOG_FIELDS):
        admission.append("LOG_QUALITY_UNKNOWN")
    elif any(fields[name]["value"] > 0 for name in LOG_FIELDS):
        admission.append("OBSERVED_LOG_ERRORS")
    return {"service.name": service, "window_start": start_utc, "window_end": end_utc,
            "evaluation_time": t, "feature_version": "if_core4_v1", "features": fields,
            "source_quality": quality, "log_window": log_window, "availability_input": availability,
            "valid_core4": valid_core4, "if_core4": vector if valid_core4 else None,
            "normal_eligible": not admission, "admission_reasons": admission}
