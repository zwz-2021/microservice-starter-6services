"""Evaluate TARGET_SCRAPE_FAILED for the six business services and emit JSON lines."""
import argparse
from dataclasses import asdict
from datetime import datetime
import json
import math
import time

from availability_rule import AvailabilityConfig, AvailabilityState, evaluate_availability
from availability_source import PrometheusQueryError, ScrapeSample, fetch_availability
from metrics_snapshot import SERVICES


def poll_availability(states, prometheus_url, evaluated_at, config):
    """Return the next per-service states and one report for this Prometheus query."""
    platform_fault = None
    try:
        samples = fetch_availability(prometheus_url, evaluated_at)
    except PrometheusQueryError as exc:
        platform_fault = {"scope": "platform", "type": "COLLECTOR_QUERY_FAILED", "reason": exc.code}
        samples = dict.fromkeys(SERVICES, ScrapeSample(None, None, "COLLECTOR_QUERY_FAILED"))

    services, events, next_states = [], [], {}
    for service in SERVICES:
        previous = states.get(service, AvailabilityState())
        sample = samples[service]
        decision = evaluate_availability(previous, evaluated_at=evaluated_at, sample_at=sample.source_time,
                                         up=sample.up, config=config, quality_reason=sample.reason)
        next_states[service] = decision.state
        if platform_fault is not None:
            continue
        services.append({"service.name": service, "up": sample.up, "source_time": sample.source_time,
                         "state": decision.state.phase, "condition_since": decision.state.since,
                         "quality_reason": decision.quality_reason, "raw_score": decision.raw_score,
                         "eligible_score": decision.eligible_score})
        if decision.opened or decision.recovered:
            events.append({"service.name": service, "type": "TARGET_SCRAPE_FAILED",
                           "transition": "OPENED" if decision.opened else "RECOVERED",
                           "condition_since": previous.since if previous.since is not None else sample.source_time,
                           "source_time": sample.source_time, "score": decision.eligible_score})
    return next_states, {"evaluated_at": evaluated_at, "config": asdict(config),
                         "platform_fault": platform_fault, "services": services, "events": events}


def _replay_time(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("replay start must include a UTC offset")
    return instant.timestamp()


def main():
    defaults = AvailabilityConfig()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    parser.add_argument("--rounds", type=int, help="stop after this many evaluations (default: continuous)")
    parser.add_argument("--replay-start", help="first historical query time with UTC offset; requires --rounds")
    parser.add_argument("--interval-seconds", type=float, default=15)
    parser.add_argument("--trigger-seconds", type=float, default=defaults.trigger_seconds)
    parser.add_argument("--recovery-seconds", type=float, default=defaults.recovery_seconds)
    parser.add_argument("--max-age-seconds", type=float, default=defaults.max_age_seconds)
    parser.add_argument("--max-gap-seconds", type=float, default=defaults.max_gap_seconds)
    args = parser.parse_args()
    if args.rounds is not None and args.rounds < 1:
        parser.error("--rounds must be positive")
    if args.replay_start is not None and args.rounds is None:
        parser.error("--replay-start requires --rounds")
    if not math.isfinite(args.interval_seconds) or args.interval_seconds <= 0:
        parser.error("--interval-seconds must be finite and positive")
    try:
        start = _replay_time(args.replay_start) if args.replay_start is not None else None
        config = AvailabilityConfig(trigger_seconds=args.trigger_seconds, recovery_seconds=args.recovery_seconds,
                                    max_age_seconds=args.max_age_seconds, max_gap_seconds=args.max_gap_seconds)
    except (ValueError, OverflowError) as exc:
        parser.error(str(exc))

    states = {}
    completed = 0
    had_query_failure = False
    try:
        while args.rounds is None or completed < args.rounds:
            tick = time.monotonic()
            at = time.time() if start is None else start + completed * args.interval_seconds
            states, report = poll_availability(states, args.prometheus, at, config)
            print(json.dumps(report, allow_nan=False), flush=True)
            had_query_failure |= report["platform_fault"] is not None
            completed += 1
            if start is None and completed != args.rounds:
                time.sleep(max(0, args.interval_seconds - (time.monotonic() - tick)))
    except KeyboardInterrupt:
        return 0
    return int(had_query_failure)


if __name__ == "__main__":
    raise SystemExit(main())
