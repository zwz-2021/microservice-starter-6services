"""Capture six-service source evidence on a 15-second UTC grid for offline replay."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time

from availability_source import PrometheusQueryError
from feature_source import WINDOW_SECONDS, fetch_feature_round
from log_window import read_log_window
from metrics_snapshot import SERVICES


CADENCE = 15
WINDOW = WINDOW_SECONDS


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")


def unix(instant):
    value = datetime.fromisoformat(instant)
    if value.tzinfo is None:
        raise ValueError("UTC offset required")
    return value.timestamp()


def capture_round(run_id, url, log_db, at):
    frame = {"runId": run_id, "queryUtc": utc(at), "readUtc": utc(time.time())}
    try:
        t, records = fetch_feature_round(url, at)
    except PrometheusQueryError as exc:
        return {**frame, "platformFault": exc.code}
    logs = {}
    for service in SERVICES:
        try:
            logs[service] = read_log_window(log_db, service, utc(t - WINDOW), utc(t))
        except (sqlite3.Error, OSError, ValueError):
            # A log-source outage does not discard valid Prometheus observations.
            logs[service] = {"service.name": service, "window_start": utc(t - WINDOW), "window_end": utc(t),
                             "log_error_count": None, "timeout_count": None, "source_quality": [],
                             "missing_reasons": ["LOG_DATABASE_UNAVAILABLE"]}
    return {**frame, "t": t, "records": records, "logs": logs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    parser.add_argument("--log-db", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="new JSONL evidence file")
    parser.add_argument("--start", help="first query upper bound, ISO time with UTC offset (default: now)")
    parser.add_argument("--rounds", type=int, help="number of 15-second polls (default: continuous)")
    parser.add_argument("--stop-file", type=Path, help="finish the current complete frame, then stop when this file exists")
    args = parser.parse_args()
    if args.rounds is not None and args.rounds <= 0:
        parser.error("--rounds must be positive")
    try:
        start = unix(args.start) if args.start else time.time()
    except (OverflowError, ValueError) as exc:
        parser.error(str(exc))
    # Give the collector a chance to commit a log-quality poll past the window end.
    # Past query slots are read at their original upper bound, without sleeping.
    try:
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            index = 0
            while args.rounds is None or index < args.rounds:
                at = start + CADENCE * index
                while time.time() < at + 3 and not (args.stop_file and args.stop_file.exists()):
                    time.sleep(min(1, max(0, at + 3 - time.time())))
                if args.stop_file and args.stop_file.exists():
                    break
                row = capture_round(args.run_id, args.prometheus, args.log_db, at)
                out.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
                out.flush()
                index += 1
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
