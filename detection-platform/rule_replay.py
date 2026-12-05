"""Evaluate Phase 3.3 feature batches and report committed rule alert transitions."""
import argparse
import json
from pathlib import Path
import sqlite3

from alert_store import AlertStore
from feature_batch import verified_inputs
from feature_capture import utc


def replay_rules(directory, database, *, emit=print):
    """Verify the entire archive before applying its windows to the results database."""
    with verified_inputs(directory) as inputs:
        return apply_inputs(inputs, database, emit=emit)


def apply_inputs(inputs, database, *, emit=print):
    """Apply ordered service windows and collection failures, printing changes after commit."""
    summary = {"windows": 0, "platformFaults": 0, "opened": 0, "recovered": 0}
    with AlertStore(database) as store:
        for item in inputs:
            if "platformFault" in item:
                store.interrupt(item["queryUtc"])
                summary["platformFaults"] += 1
                continue
            for change in store.process_window(item):
                emit(json.dumps({**change, "observedUtc": utc(change["observed_at"])}, allow_nan=False))
                summary[change["transition"].lower()] += 1
            summary["windows"] += 1
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="verified Phase 3.3 batch directory")
    parser.add_argument("--db", required=True, type=Path, help="dedicated rule results SQLite file")
    args = parser.parse_args()
    try:
        summary = replay_rules(args.directory, args.db, emit=lambda line: print(line, flush=True))
    except (OSError, EOFError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Rule replay failed: {exc}\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
