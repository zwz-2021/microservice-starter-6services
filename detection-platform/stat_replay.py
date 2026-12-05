"""Compare Median/MAD and Z-Score for each service's observed P95 in a verified capture."""
import argparse
import json
from pathlib import Path
import sys

from availability_rule import AvailabilityConfig, AvailabilityState, evaluate_availability
from feature_batch import EVIDENCE, verified_inputs
from feature_capture import CADENCE, WINDOW, unix
from feature_window import MAX_AGE
from metrics_snapshot import SERVICES
from stat_baseline import BaselinePolicy, BaselineSeries, MetricPolicy
from window_rules import RULES, evaluate_window


METRIC = "p95_latency_seconds"
POLICY_VERSION = "p95_stat_v1"
MIN_REQUESTS = 100
MAX_OBSERVATION_GAP = AvailabilityConfig().max_gap_seconds
TRAFFIC_LIMITS = {"LOW_TRAFFIC", "NO_TRAFFIC"}
CACHED = {"DUPLICATE_SAMPLE", "DUPLICATE_SOURCE", "OUT_OF_ORDER_SAMPLE"}
COVERAGE_REASONS = {"INSUFFICIENT_SCRAPE_COVERAGE", "INSUFFICIENT_HTTP_COUNT_COVERAGE",
                    "INSUFFICIENT_HTTP_BUCKET_COVERAGE"}
METRIC_POLICY = MetricPolicy(scale_floor=0.001, min_effect=0.002, tail_seconds=WINDOW)
PROFILES = {
    "default": BaselinePolicy(),
    "short": BaselinePolicy(window_seconds=300, min_points=16, min_span_seconds=240),
}


def _observation(row, decisions):
    availability = row["availability_input"]
    available = decisions["TARGET_SCRAPE_FAILED"]
    if available.raw_score is None:
        return None, available.quality_reason
    if availability["up"] != 1:
        return None, "TARGET_DOWN"
    fields = row["features"]
    requests = fields["request_count_estimate"]
    query = unix(row["queryUtc"])
    if requests["value"] is not None and query - requests["source_time"] <= MAX_AGE and requests["value"] < MIN_REQUESTS:
        return None, "NO_TRAFFIC" if requests["value"] == 0 else "LOW_TRAFFIC"
    p95 = decisions["HTTP_P95_HIGH"]
    if p95.raw_score is None:
        return None, p95.quality_reason
    metric = fields[METRIC]
    stamps = (availability["sample_at"], requests["source_time"], metric["source_time"])
    if query - min(stamps) > MAX_AGE:
        return None, "STALE_SOURCE"
    if max(stamps) - min(stamps) > CADENCE:
        return None, "SOURCE_TIME_MISMATCH"
    return metric["value"], None


def _observation_gap(row, clocks, reason):
    """Track observation clocks even while a low-traffic P95 cannot be scored."""
    t = row["evaluation_time"]
    fields = row["features"]
    stamps = {"record": t, "query": unix(row["queryUtc"]), "up": row["availability_input"]["sample_at"],
              "requests": fields["request_count_estimate"]["source_time"], "p95": fields[METRIC]["source_time"]}
    if reason in TRAFFIC_LIMITS:
        stamps["p95"] = None
    if reason == "TARGET_DOWN":
        stamps["requests"] = stamps["p95"] = None
    gap = False
    for name, at in stamps.items():
        if at is None:
            clocks.pop(name, None)
            continue
        previous = clocks.get(name)
        if previous is None or at > previous[0]:
            if previous is not None and at - previous[0] > MAX_OBSERVATION_GAP:
                gap = True
            clocks[name] = (at, t)
        elif t - previous[1] > MAX_OBSERVATION_GAP:
            gap = True
    return gap


def _coverage_fault_at(row):
    """Date a historical coverage gap only if current sources and the scrape grid account for it."""
    t = row["evaluation_time"]
    quality = row["source_quality"]
    scrapes = quality["scrapes"]
    fields = row["features"]
    reasons = set(fields[METRIC]["missing_reasons"] + fields["request_count_estimate"]["missing_reasons"])
    if reasons - COVERAGE_REASONS - TRAFFIC_LIMITS or len(scrapes) != quality["expected_scrapes"]:
        return t
    stamps = [t - WINDOW, *(at for at, _ in scrapes), t]
    if any(right - left > MAX_OBSERVATION_GAP for left, right in zip(stamps, stamps[1:])):
        return t
    # One Prometheus target supplies up, the histogram and request counters at
    # the same scrape timestamp. The latest successful scrape must contain both
    # families; otherwise the required input is still unknown at this window.
    sources = quality["source_times"]
    complete = set(sources.get("http_count", ())) & set(sources.get("http_bucket", ()))
    if scrapes[-1][1] != 1 or scrapes[-1][0] not in complete:
        return t
    missed = [at for at, up in scrapes if up == 0 or at not in complete]
    return max(missed, default=t)


def _guards(row, decisions, reason, interrupted, gap, last_down):
    t = row["evaluation_time"]
    guards = {}
    if interrupted:
        guards["COLLECTOR_QUERY_FAILED"] = min(t, unix(interrupted["queryUtc"]))
    if gap:
        guards["OBSERVATION_GAP"] = t
    for code, decision in decisions.items():
        if decision.state.phase != "NORMAL" or decision.recovered:
            guards[code] = last_down if code == "TARGET_SCRAPE_FAILED" and last_down is not None else t
    # These fields describe the support interval already observed at this poll.
    if any(up == 0 for _, up in row["source_quality"]["scrapes"]):
        guards["SCRAPE_FAILURE_IN_WINDOW"] = last_down
    fields = row["features"]
    log_counts = (fields[name]["value"] for name in ("log_error_count", "timeout_count"))
    if any(count is not None and count > 0 for count in log_counts):
        guards["OBSERVED_LOG_ERRORS"] = t
    if fields["error_rate"]["value"] is not None and fields["error_rate"]["value"] > 0:
        guards["OBSERVED_HTTP_ERRORS"] = t
    if reason and reason != "TARGET_DOWN" and reason not in TRAFFIC_LIMITS and reason not in CACHED:
        guards[reason] = _coverage_fault_at(row) if reason in COVERAGE_REASONS else t
    return guards


def _compare(inputs, services, profile):
    services = tuple(services)
    if not services or set(services) - set(SERVICES):
        raise ValueError("Choose at least one of the six business services")
    policy = PROFILES[profile]
    states = {service: {rule.code: AvailabilityState() for rule in RULES} for service in services}
    series = {}
    interruptions = {}
    clocks = {service: {} for service in services}
    last_down = dict.fromkeys(services)
    for row in inputs:
        if "platformFault" in row:
            query = unix(row["queryUtc"])
            for service, checkpoints in states.items():
                interruptions[service] = {"queryUtc": row["queryUtc"], "cause": row["platformFault"]}
                for code, state in checkpoints.items():
                    checkpoints[code] = evaluate_availability(state, evaluated_at=query, up=None, sample_at=None,
                                                              quality_reason="COLLECTOR_QUERY_FAILED").state
            continue
        service = row["service.name"]
        if service not in states:
            continue
        checkpoints = states[service]
        decisions = {rule.code: evaluate_window(rule, checkpoints[rule.code], row) for rule in RULES}
        checkpoints.update({code: decision.state for code, decision in decisions.items()})
        value, reason = _observation(row, decisions)
        interrupted = interruptions.pop(service, None)
        failed_scrapes = [at for at, up in row["source_quality"]["scrapes"] if up == 0]
        if failed_scrapes:
            last_down[service] = failed_scrapes[-1]
        gap = _observation_gap(row, clocks[service], reason)
        guard_times = _guards(row, decisions, reason, interrupted, gap, last_down[service])
        guards = list(guard_times)
        key = (service, METRIC, row["feature_version"])
        if key not in series:
            series[key] = BaselineSeries(METRIC_POLICY, policy)
        guard_at = max(guard_times.values(), default=None)
        result = series[key].update(row["evaluation_time"], value, reason=reason,
                                    guard=guards[0] if guards else None, guard_at=guard_at)

        # Retrospective batch labels are attached only after this observation's decision.
        feature = row["features"][METRIC]
        yield {
            "runId": row["runId"], "service.name": service, "metric": METRIC, "unit": "seconds",
            "feature_version": row["feature_version"], "policy_version": POLICY_VERSION,
            "profile": profile, "window_seconds": policy.window_seconds,
            "gap_seconds": policy.gap_seconds, "queryUtc": row["queryUtc"], "evaluation_time": row["evaluation_time"],
            "window_start": row["window_start"], "window_end": row["window_end"], "source_time": feature["source_time"],
            "raw_value": feature["raw_value"], "value": value, "input_reason": reason,
            "request_count_estimate": row["features"]["request_count_estimate"]["value"],
            "request_source_time": row["features"]["request_count_estimate"]["source_time"],
            "min_request_count": MIN_REQUESTS, "log_error_count": row["features"]["log_error_count"]["value"],
            "timeout_count": row["features"]["timeout_count"]["value"], "error_rate": row["features"]["error_rate"]["value"],
            "availability_input": row["availability_input"], "guards": guards, "platform_fault": interrupted,
            "rules": {code: decision.state.phase for code, decision in decisions.items()},
            "evidence_artifact": EVIDENCE, "labels": row["labels"], **result,
        }


def replay_statistics(directory, *, services=SERVICES, profile="default"):
    with verified_inputs(directory, include_source_times=True) as inputs:
        yield from _compare(inputs, services, profile)


def _write(rows, stream):
    for row in rows:
        print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="verified Phase 3.3 batch")
    parser.add_argument("--service", choices=SERVICES, action="append", help="select a service (repeatable, default all)")
    parser.add_argument("--profile", choices=PROFILES, default="default", help="default 30m, short 5m diagnostic")
    parser.add_argument("--output", type=Path, help="new UTF-8 JSONL file (default stdout)")
    args = parser.parse_args()
    try:
        with verified_inputs(args.directory, include_source_times=True) as inputs:
            rows = _compare(inputs, args.service or SERVICES, args.profile)
            if args.output is None:
                _write(rows, sys.stdout)
            else:
                stream = args.output.open("x", encoding="utf-8", newline="\n")
                try:
                    with stream:
                        _write(rows, stream)
                except BaseException:
                    args.output.unlink(missing_ok=True)
                    raise
    except (OSError, EOFError, ValueError) as exc:
        parser.exit(1, f"Statistical replay failed: {exc}\n")


if __name__ == "__main__":
    main()
