"""Apply alert rules to an append-only JSONL file written by feature_capture.py."""
import argparse
from collections import deque
import json
from pathlib import Path
import sqlite3
import time

from feature_capture import CADENCE, WINDOW, unix
from feature_source import RECORD_LOOKBACK_SECONDS
from feature_window import build_feature_window
from metrics_snapshot import SERVICES
from rule_replay import apply_inputs


def read_frames(stream, follow):
    """A newline commits one capture frame. A concurrent append may split UTF-8 bytes."""
    pending = bytearray()
    line_number = 1
    while True:
        chunk = stream.readline()
        if chunk:
            pending.extend(chunk)
            if chunk.endswith(b"\n"):
                try:
                    frame = json.loads(pending)
                except ValueError as exc:
                    raise ValueError(f"Invalid JSON in capture line {line_number}") from exc
                pending.clear()
                line_number += 1
                yield frame
        elif follow:
            time.sleep(0.5)
        elif pending:
            raise ValueError(f"Incomplete capture line {line_number}; retry after the writer appends its newline")
        else:
            return


def _inputs(frames, artifact):
    history = {service: deque(maxlen=WINDOW // CADENCE + 1) for service in SERVICES}
    run_id = previous_query = last_t = None
    for frame in frames:
        query = unix(frame["queryUtc"])
        if run_id is None:
            run_id = frame["runId"]
        if (not isinstance(run_id, str) or not run_id or frame["runId"] != run_id
                or (previous_query is not None and query <= previous_query)):
            raise ValueError("Evidence must contain one run in strictly ascending query order")
        previous_query = query
        if "platformFault" in frame:
            yield frame
            continue
        t = frame["t"]
        if (not 0 <= query - t <= RECORD_LOOKBACK_SECONDS or set(frame["records"]) != set(SERVICES)
                or set(frame["logs"]) != set(SERVICES)):
            raise ValueError("Invalid recording time or incomplete service inventory")
        if last_t is not None and t <= last_t:
            continue
        last_t = t
        # Validate all six service windows before submitting any from this frame.
        rows = [build_feature_window(service, t, frame["records"][service], log_window=frame["logs"][service],
                                     history=history[service]) for service in SERVICES]
        for row in rows:
            row.update(runId=run_id, queryUtc=frame["queryUtc"], evidence_artifact=artifact)
            history[row["service.name"]].append(row)
            yield row


def stream_rules(capture, database, *, follow=False, emit=print):
    with capture.open("rb") as stream:
        if database.exists() and capture.samefile(database):
            raise ValueError("The capture file and the alert database must have different paths")
        return apply_inputs(_inputs(read_frames(stream, follow), capture.name), database, emit=emit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path, help="existing single-run capture JSONL")
    parser.add_argument("--db", type=Path, required=True, help="dedicated rule results SQLite file")
    parser.add_argument("--follow", action="store_true", help="wait for further complete frames at EOF")
    args = parser.parse_args()
    try:
        summary = stream_rules(args.frames, args.db, follow=args.follow, emit=lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        parser.exit(1, f"Rule stream failed: {exc}\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
