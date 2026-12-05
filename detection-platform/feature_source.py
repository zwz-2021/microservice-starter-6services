"""Read a six-service feature round from original Prometheus range-vector samples."""
from http.client import HTTPException
import json
import math
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from availability_source import PrometheusQueryError
from metrics_snapshot import RULE_FIELDS, SERVICES


WINDOW_SECONDS = 120
RECORD_LOOKBACK_SECONDS = 45
RECORD_QUERY = '{__name__=~"' + "|".join(RULE_FIELDS) + '"}[45s]'
SOURCE_TYPES = {
    "http_server_requests_seconds_count": "http_count",
    "http_server_requests_seconds_sum": "http_sum",
    "http_server_requests_seconds_bucket": "http_bucket",
    "process_cpu_usage": "cpu",
    "jvm_memory_used_bytes": "heap_used",
    "jvm_memory_max_bytes": "heap_max",
}
# An absent label matches the empty string. Keep the heap pools and just the
# +Inf bucket of each histogram as evidence of that family's scrape times.
SOURCE_QUERY = ('{__name__=~"up|' + "|".join(SOURCE_TYPES)
                + '",job="business",area=~"|heap",le=~"|[+]Inf",uri!~"/actuator(/.*)?"}[2m]')
COUNT_RATES = {"request_count_estimate": "request_rate", "error_count_estimate": "errors_5xx_per_second"}


def _matrix(base_url, query, at, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PrometheusQueryError("TRANSPORT_ERROR")
    params = urlencode({"query": query, "time": at})
    try:
        with urlopen(base_url.rstrip("/") + "/api/v1/query?" + params, timeout=remaining) as response:
            payload = json.load(response)
    except HTTPError as exc:
        exc.close()
        raise PrometheusQueryError("HTTP_ERROR") from None
    except (OSError, HTTPException):
        raise PrometheusQueryError("TRANSPORT_ERROR") from None
    except (ValueError, RecursionError):
        raise PrometheusQueryError("INVALID_RESPONSE") from None
    if not isinstance(payload, dict):
        raise PrometheusQueryError("INVALID_RESPONSE")
    if payload.get("status") == "error":
        raise PrometheusQueryError("API_ERROR")
    if payload.get("warnings"):
        raise PrometheusQueryError("PARTIAL_RESPONSE")
    data = payload.get("data")
    if (payload.get("status") != "success" or not isinstance(data, dict)
            or data.get("resultType") != "matrix" or not isinstance(data.get("result"), list)):
        raise PrometheusQueryError("INVALID_RESPONSE")
    return data["result"]


def _series(rows, at, seconds):
    """Yield source samples in (at-seconds, at], retaining real sample timestamps."""
    for row in rows:
        labels = row.get("metric") if isinstance(row, dict) else None
        if (not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values())
                or not labels.get("__name__") or not labels.get("service_name")
                or not isinstance(row.get("values"), list)):
            raise PrometheusQueryError("INVALID_RESPONSE")
        if labels["service_name"] not in SERVICES:
            continue
        points = []
        for pair in row["values"]:
            if (not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) not in (int, float)
                    or not isinstance(pair[1], str)):
                raise PrometheusQueryError("INVALID_RESPONSE")
            stamp, encoded = pair
            if not at - seconds <= stamp <= at or (points and stamp <= points[-1][0]):
                raise PrometheusQueryError("INVALID_RESPONSE")
            # Older Prometheus versions also returned samples on the left edge.
            if stamp == at - seconds:
                continue
            try:
                value = float(encoded)
            except ValueError:
                raise PrometheusQueryError("INVALID_RESPONSE") from None
            points.append((stamp, value if math.isfinite(value) else None))
        if points:
            yield labels["service_name"], labels, points


def _rule_rows(rows, observed_at):
    by_service = {service: {} for service in SERVICES}
    for service, labels, points in _series(rows, observed_at, RECORD_LOOKBACK_SECONDS):
        field = RULE_FIELDS.get(labels["__name__"])
        if field is None:
            raise PrometheusQueryError("INVALID_RESPONSE")
        by_service[service].setdefault(field, []).append(points)
    anchors = []
    for fields in by_service.values():
        up = fields.get("availability", [])
        if len(up) == 1 and up[0][-1][1] in (0, 1):
            anchors.append(up[0][-1][0])
    if not anchors:
        raise PrometheusQueryError("NO_RECORDING_TIME")
    return max(anchors), by_service


def _recorded_fields(fields, at):
    raw, record_times, reasons = {}, {}, {}
    for field in RULE_FIELDS.values():
        series = fields.get(field, [])
        value, stamp, reason = None, None, "MISSING_SERIES"
        if len(series) > 1:
            reason = "AMBIGUOUS_SERIES"
        elif series:
            for candidate, reading in reversed(series[0]):
                if candidate <= at:
                    value, stamp = reading, candidate
                    reason = None if value is not None else "INVALID_VALUE"
                    if stamp != at:
                        reason = "RECORD_TIME_MISMATCH"
                    break
        raw[field], record_times[field], reasons[field] = value, stamp, reason
    # For a counter, increase over a window is rate over that window multiplied
    # by its seconds. The recorded rates already handle resets per series and
    # use the business-service meter filter. Keep zero versus absent 5xx intact.
    for count, rate in COUNT_RATES.items():
        record_times[count], reasons[count] = record_times[rate], reasons[rate]
        estimate = None if raw[rate] is None else raw[rate] * WINDOW_SECONDS
        if estimate is not None and not math.isfinite(estimate):
            estimate, reasons[count] = None, "INVALID_VALUE"
        raw[count] = estimate
    return {"raw": raw, "record_times": record_times, "missing_reasons": reasons}


def _scrape_evidence(series):
    source_times = {family: set() for family in (*SOURCE_TYPES.values(), "http_5xx")}
    up = [(labels, points) for labels, points in series if labels["__name__"] == "up"]
    reason, scrapes = None, []
    if not up:
        reason = "TARGET_MISSING"
    elif len(up) != 1:
        reason = "AMBIGUOUS_TARGET"
    else:
        target, samples = up[0]
        if any(value not in (0, 1) for _, value in samples):
            reason = "INVALID_VALUE"
        else:
            scrapes = [[stamp, int(value)] for stamp, value in samples]
        for labels, points in series:
            family = SOURCE_TYPES.get(labels["__name__"])
            if family is None:
                continue
            if any(labels.get(k) != v for k, v in target.items() if k != "__name__"):
                reason = "AMBIGUOUS_TARGET"
                continue
            stamps = {stamp for stamp, value in points if value is not None and value >= 0
                      and (family != "heap_max" or value > 0) and (family != "cpu" or value <= 1)}
            source_times[family].update(stamps)
            if family == "http_count" and len(labels.get("status", "")) == 3 and labels["status"].startswith("5"):
                source_times["http_5xx"].update(stamps)
    return {"scrapes": scrapes, "scrape_reason": reason,
            "source_times": {family: sorted(stamps) for family, stamps in source_times.items()}}


def fetch_feature_round(prometheus_url, observed_at):
    """Return (actual recording time, per-service records) with raw values and evidence."""
    if type(observed_at) not in (float, int) or not math.isfinite(observed_at):
        raise ValueError("Observation time must be finite Unix seconds")
    observed_at = math.floor(observed_at * 1000) / 1000
    deadline = time.monotonic() + 12
    rows = _matrix(prometheus_url, RECORD_QUERY, observed_at, deadline)
    at, rules = _rule_rows(rows, observed_at)
    source = {service: [] for service in SERVICES}
    rows = _matrix(prometheus_url, SOURCE_QUERY, at, deadline)
    for service, labels, points in _series(rows, at, WINDOW_SECONDS):
        if (labels.get("job") != "business" or not labels.get("instance")
                or labels["__name__"] not in ("up", *SOURCE_TYPES)):
            raise PrometheusQueryError("INVALID_RESPONSE")
        source[service].append((labels, points))
    return at, {service: {**_recorded_fields(rules[service], at), **_scrape_evidence(source[service])}
                for service in SERVICES}
