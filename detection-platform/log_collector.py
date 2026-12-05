"""Incrementally collect the six services' UTF-8 JSON lines into a local SQLite file."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from uuid import uuid4
import zlib

from log_record import MAX_LINE_BYTES, normalize_timestamp, parse_event
from metrics_snapshot import SERVICES


ZERO = bytes(32)
ARCHIVE = re.compile(r"\.(?:(\d{4}-\d\d-\d\d)\.)?(\d+)(\.gz)?$")
APP_ID = 0x4C4F4732
SCHEMA = (
    "CREATE TABLE input_root (path TEXT NOT NULL)",
    """CREATE TABLE log_files (
        service TEXT NOT NULL, identity TEXT NOT NULL, offset INTEGER NOT NULL,
        chain BLOB NOT NULL, anchor BLOB NOT NULL, compressed INTEGER NOT NULL,
        disk_size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
        PRIMARY KEY (service, identity))""",
    """CREATE TABLE log_events (
        id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, service TEXT NOT NULL,
        level TEXT NOT NULL, error_type TEXT, message TEXT NOT NULL, http_method TEXT,
        route TEXT, status INTEGER, duration_ms INTEGER, trace_id TEXT, request_id TEXT)""",
    "CREATE INDEX log_events_service_time ON log_events(service, timestamp)",
)
QUALITY_SCHEMA = (
    """CREATE TABLE log_collection_rounds (
        id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL)""",
    "CREATE INDEX log_rounds_observed_at ON log_collection_rounds(observed_at)",
    """CREATE TABLE log_source_quality (
        round_id INTEGER NOT NULL REFERENCES log_collection_rounds(id), service TEXT NOT NULL,
        inserted INTEGER NOT NULL, rejected INTEGER NOT NULL, missing INTEGER,
        deferred INTEGER NOT NULL, discontinuities INTEGER NOT NULL, error TEXT,
        PRIMARY KEY (round_id, service))""",
)
INSERT_EVENT = """INSERT INTO log_events
    (timestamp, service, level, error_type, message, http_method, route, status,
     duration_ms, trace_id, request_id)
    VALUES (:timestamp, :service, :level, :error_type, :message, :http_method, :route,
            :status, :duration_ms, :trace_id, :request_id)"""


class SourceProblem(OSError):
    """A stable diagnostic code safe to include in the per-service report."""


def initialize(db, root):
    with db:
        db.execute("BEGIN IMMEDIATE")
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if app_id == 0 and version == 0 and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            if not root.is_dir():
                raise ValueError("Log directory must exist to initialize a new collector database")
            for statement in SCHEMA:
                db.execute(statement)
            db.execute("INSERT INTO input_root VALUES (?)", (str(root),))
            db.execute(f"PRAGMA application_id={APP_ID}")
            version = 1
        elif app_id != APP_ID or version not in (1, 2):
            raise ValueError("Expected a version 1 or 2 log collector database")
        roots = db.execute("SELECT path FROM input_root LIMIT 2").fetchall()
        if len(roots) != 1 or not isinstance(roots[0][0], str) or Path(roots[0][0]) != root:
            raise ValueError("Collector database belongs to a different log directory")
        if version == 1:
            for statement in QUALITY_SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=2")


def file_id(stat):
    if not stat.st_ino:
        raise SourceProblem("no_file_identity")
    return f"{stat.st_dev}:{stat.st_ino}:{getattr(stat, 'st_birthtime_ns', 0)}"


def inventory(root, service):
    base = service + ".log"
    entries = []
    # Compose bind-mounts one host directory per writer. Native runs may
    # place the six files directly under root. Never mix two feeds per service.
    nested = root / service
    folder = nested if nested.is_dir() else root
    if folder != root and any(root.glob(base + "*")):
        raise SourceProblem("conflicting_input_directories")
    for path in folder.iterdir():
        if not path.name.startswith(base):
            continue
        suffix = path.name[len(base):]
        match = ARCHIVE.fullmatch(suffix)
        if not suffix:
            order = (2, "", 0)
        elif match:
            day, number, _ = match.groups()
            order = (1, day, int(number)) if day else (0, "", -int(number))
        else:
            continue
        if path.is_symlink() or not path.is_file():
            continue
        entries.append((order, path, file_id(path.stat())))
    # Register plain sources first, even on the very first poll. This lets us
    # recognise a gzip copy that is visible before its writer unlinks the plain file.
    return sorted(entries, key=lambda entry: (entry[1].suffix == ".gz", entry[0]))


def complete_lines(stream, end=None):
    """Yield end offset, bounded payload (None for oversize), raw line digest."""
    while end is None or stream.tell() < end:
        cap = MAX_LINE_BYTES + 1 if end is None else min(MAX_LINE_BYTES + 1, end - stream.tell())
        chunk = stream.readline(cap)
        if not chunk:
            return
        digest = hashlib.sha256(chunk)
        raw = chunk if len(chunk) <= MAX_LINE_BYTES else None
        while not chunk.endswith(b"\n"):
            cap = MAX_LINE_BYTES + 1 if end is None else min(MAX_LINE_BYTES + 1, end - stream.tell())
            chunk = stream.readline(cap)
            if not chunk:
                return  # The next pass starts at the previous complete newline.
            raw = None
            digest.update(chunk)
        yield stream.tell(), raw, digest.digest()


def extend(chain, digest):
    return hashlib.sha256(chain + digest).digest()


def anchor(stream, offset):
    """Short boundary check on hot files without rereading the consumed prefix."""
    start = max(0, offset - 256)
    stream.seek(start)
    data = stream.read(offset - start)
    return hashlib.sha256(data).digest() if len(data) == offset - start else None


def compressed_predecessor(db, service, stream):
    # Compression assigns a new identity. Prove the whole committed prefix;
    # the caller defers the handoff for as long as the original is visible.
    matches = []
    for row in db.execute("SELECT * FROM log_files WHERE service=? AND compressed=0 AND offset>0",
                          (service,)):
        if anchor(stream, row["offset"]) != row["anchor"]:
            continue
        stream.seek(0)
        chain = ZERO
        for _, _, digest in complete_lines(stream, row["offset"]):
            chain = extend(chain, digest)
        if chain == row["chain"]:
            matches.append(row)
    if len(matches) > 1:
        raise SourceProblem("ambiguous_archive")
    return matches[0] if matches else None


def consume(db, service, path, identity, visible, totals):
    compressed = path.suffix == ".gz"
    with path.open("rb") as disk:
        stat = os.fstat(disk.fileno())
        if file_id(stat) != identity:
            raise SourceProblem("rotation_in_progress")
        if compressed and stat.st_size == 0:
            # gzip accepts a zero-byte file as EOF. The compressor may only
            # have created its destination; do not register it before handoff.
            raise SourceProblem("gzip_incomplete")
        row = db.execute("SELECT * FROM log_files WHERE service=? AND identity=?",
                         (service, identity)).fetchone()
        if row and compressed and row["compressed"] and (row["disk_size"], row["mtime_ns"]) == (
                stat.st_size, stat.st_mtime_ns):
            return  # Already verified the gzip trailer at EOF on its first pass.
        stream = gzip.GzipFile(fileobj=disk) if compressed else disk
        try:
            if row and bool(row["compressed"]) != compressed:
                # An inode can be recycled immediately after a plain generation
                # disappears (especially on Linux). Keep it eligible for handoff.
                retire(db, row)
                row = None
            if row and anchor(stream, row["offset"]) != row["anchor"]:
                retire(db, row)
                totals["discontinuities"] += 1
                row = None
            if not row and compressed:
                row = compressed_predecessor(db, service, stream)
                if row:
                    if row["identity"] in visible:
                        totals["deferred"] += 1
                        return
                    db.execute("DELETE FROM log_files WHERE service=? AND identity=?",
                               (service, row["identity"]))
            offset, chain = (row["offset"], row["chain"]) if row else (0, ZERO)
            if row and not compressed and offset == stat.st_size:
                return
            stream.seek(offset)
            for offset, raw, digest in complete_lines(stream, None if compressed else stat.st_size):
                try:
                    if raw is None:
                        raise ValueError("oversize")
                    event = parse_event(raw, service)
                except ValueError:
                    totals["rejected"] += 1
                else:
                    db.execute(INSERT_EVENT, event)
                    totals["inserted"] += 1
                chain = extend(chain, digest)
            boundary = anchor(stream, offset)
            if boundary is None:
                raise SourceProblem("source_shortened")
            db.execute("INSERT OR REPLACE INTO log_files VALUES (?,?,?,?,?,?,?,?)",
                       (service, identity, offset, chain, boundary, int(compressed),
                        stat.st_size, stat.st_mtime_ns))
        finally:
            if compressed:
                stream.close()


def retire(db, row):
    key = (row["service"], row["identity"])
    if row["compressed"]:
        db.execute("DELETE FROM log_files WHERE service=? AND identity=?", key)
    else:
        db.execute("UPDATE log_files SET identity=? WHERE service=? AND identity=?",
                   ("retired:" + uuid4().hex, *key))


def collect_service(db, root, round_id, service):
    totals = {"inserted": 0, "rejected": 0, "missing": None, "deferred": 0,
              "discontinuities": 0}
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("SAVEPOINT service_input")
        try:
            # A newer collector may have started between service commits.
            # Its cursor must never be consumed on behalf of this older round.
            if db.execute("SELECT MAX(id) FROM log_collection_rounds").fetchone()[0] != round_id:
                raise SourceProblem("round_superseded")
            entries = inventory(root, service)
            visible = {identity for _, _, identity in entries}
            totals["missing"] = not any(order[0] == 2 for order, _, _ in entries)
            for _, path, identity in entries:
                consume(db, service, path, identity, visible, totals)
        except (OSError, EOFError, zlib.error) as exc:
            # Report the failed read alongside the unchanged input checkpoint.
            db.execute("ROLLBACK TO service_input")
            if isinstance(exc, (FileNotFoundError, NotADirectoryError)) and exc.filename == str(root):
                totals["missing"] = True
            reason = str(exc) if isinstance(exc, SourceProblem) else type(exc).__name__
            totals.update(inserted=0, rejected=0, deferred=0, discontinuities=0, error=reason)
        db.execute("RELEASE service_input")
        db.execute(
            """INSERT INTO log_source_quality
               (round_id, service, inserted, rejected, missing, deferred, discontinuities, error)
               VALUES (:round_id, :service, :inserted, :rejected, :missing, :deferred,
                       :discontinuities, :error)""",
            {**totals, "round_id": round_id, "service": service, "error": totals.get("error")},
        )
    return totals


def collect_once(log_dir: Path, db_path: Path, *, observed_at=None):
    """Scan all services; observed_at can supply the recorded poll time for replay."""
    root = Path(log_dir).resolve()
    db_path = Path(db_path).resolve()
    if not root.is_dir() and not db_path.is_file():
        raise ValueError("Log directory must exist to initialize a new collector database")
    for service in SERVICES:
        if db_path.parent in (root, root / service) and db_path.name.startswith(service + ".log"):
            raise ValueError("The collector database must be separate from its input logs")
    if observed_at is not None:
        observed_at = normalize_timestamp(observed_at)
    with closing(sqlite3.connect(db_path, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        initialize(db, root)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if observed_at is None:
                observed_at = normalize_timestamp(datetime.now(timezone.utc).isoformat())
            latest = db.execute("SELECT MAX(observed_at) FROM log_collection_rounds").fetchone()[0]
            if latest is not None and observed_at < latest:
                raise ValueError("Collection round time cannot precede the last round. "
                                 "Log event timestamps may arrive in any order.")
            round_id = db.execute("INSERT INTO log_collection_rounds(observed_at) VALUES (?)",
                                  (observed_at,)).lastrowid
        return {service: collect_service(db, root, round_id, service) for service in SERVICES}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--follow", action="store_true", help="poll until interrupted")
    parser.add_argument("--interval", type=float, default=2.0, help="poll interval in seconds")
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval must be finite and positive")
    try:
        while True:
            result = collect_once(args.log_dir, args.db)
            print(json.dumps(result, separators=(",", ":")), flush=True)
            if not args.follow:
                return int(any("error" in totals for totals in result.values()))
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except (sqlite3.Error, OSError, ValueError) as exc:
        print(f"Collection failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
