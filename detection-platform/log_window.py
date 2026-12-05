"""Read one service's log counts and the collection evidence for (start, end]."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3

from log_collector import APP_ID
from log_record import normalize_timestamp
from metrics_snapshot import SERVICES


SOURCE_QUALITY = """
    SELECT r.id AS round_id, r.observed_at, q.inserted, q.rejected, q.missing,
           q.deferred, q.discontinuities, q.error
    FROM log_collection_rounds AS r
    LEFT JOIN log_source_quality AS q ON q.round_id = r.id AND q.service = :service
    WHERE r.observed_at BETWEEN
        COALESCE((SELECT MAX(observed_at) FROM log_collection_rounds WHERE observed_at <= :start), :start)
        AND COALESCE((SELECT MIN(observed_at) FROM log_collection_rounds WHERE observed_at >= :end), :end)
    ORDER BY r.observed_at, r.id
"""
EVENT_COUNTS = """
    SELECT COUNT(*) AS log_error_count,
           COUNT(*) FILTER (WHERE error_type = 'TIMEOUT') AS timeout_count
    FROM log_events
    WHERE service = :service AND timestamp > :start AND timestamp <= :end
      AND (message <> 'http_request' OR
           (route <> '/actuator' AND route NOT GLOB '/actuator/*'))
      AND (error_type IN ('TIMEOUT', 'DB_CONNECTION_FAILURE', 'HTTP_5XX')
           OR (message = 'http_request' AND status BETWEEN 500 AND 599)
           OR (message = 'application_log' AND level = 'ERROR'
               AND (error_type = 'OTHER' OR error_type IS NULL)))
"""


def _nanoseconds(utc):
    # The database stores canonical UTC with nine fractional digits. datetime
    # can compare the whole seconds but would truncate the last three digits.
    seconds = (datetime.fromisoformat(utc[:19]) - datetime(1970, 1, 1)) // timedelta(seconds=1)
    return seconds * 1_000_000_000 + int(utc[20:29])


def _missing_reasons(quality, start, end, max_gap_seconds):
    if not quality:
        return ["no_source_history"]
    reasons = set()
    if quality[0]["observed_at"] > start:
        reasons.add("unobserved_start")
    if quality[-1]["observed_at"] < end:
        reasons.add("unobserved_end")

    previous = None
    for row in quality:
        current = _nanoseconds(row["observed_at"])
        if previous is not None and current - previous > max_gap_seconds * 1_000_000_000:
            reasons.add("collection_gap")
        previous = current
        if row["inserted"] is None:  # Collector stopped before this service committed.
            reasons.add("round_not_collected")
            continue
        for field, reason in (("missing", "source_missing"), ("error", "source_read_error"),
                              ("rejected", "rejected_lines"), ("deferred", "deferred_archive"),
                              ("discontinuities", "source_discontinuity")):
            if row[field]:
                reasons.add(reason)
    return sorted(reasons)


def read_log_window(db_path, service, start, end, *, max_gap_seconds=30):
    """Count committed events in one read snapshot, gated by polls bracketing the window."""
    if service not in SERVICES:
        raise ValueError("Unknown business service")
    start, end = normalize_timestamp(start), normalize_timestamp(end)
    if start >= end:
        raise ValueError("Window start must precede end")
    if type(max_gap_seconds) is not int or max_gap_seconds <= 0:
        raise ValueError("max_gap_seconds must be a positive integer")
    params = {"service": service, "start": start, "end": end}
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID or version not in (1, 2):
            raise ValueError("Expected a version 1 or 2 log collector database")
        quality = []
        if version == 2:
            for row in db.execute(SOURCE_QUALITY, params):
                report = dict(row)
                if report["missing"] is not None:
                    report["missing"] = bool(report["missing"])
                quality.append(report)
        reasons = _missing_reasons(quality, start, end, max_gap_seconds)
        counts = {"log_error_count": None, "timeout_count": None}
        if not reasons:
            counts = dict(db.execute(EVENT_COUNTS, params).fetchone())
    return {
        "service.name": service, "window_start": start, "window_end": end,
        "max_gap_seconds": max_gap_seconds, **counts,
        "is_missing": {field: value is None for field, value in counts.items()},
        "missing_reasons": reasons, "source_quality": quality,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--service", required=True, choices=SERVICES)
    parser.add_argument("--start", required=True, help="exclusive ISO timestamp with UTC offset")
    parser.add_argument("--end", required=True, help="inclusive ISO timestamp with UTC offset")
    parser.add_argument("--max-gap-seconds", type=int, default=30,
                        help="largest accepted interval between collection rounds (default: 30)")
    args = parser.parse_args()
    try:
        result = read_log_window(args.db, args.service, args.start, args.end,
                                 max_gap_seconds=args.max_gap_seconds)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Log window query failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
