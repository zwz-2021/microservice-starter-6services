"""Atomically checkpoint service rules and their alert episodes in a dedicated SQLite file."""
from dataclasses import asdict, fields
import json
from pathlib import Path
import sqlite3

from availability_rule import AvailabilityState, evaluate_availability
from feature_capture import unix
from metrics_snapshot import SERVICES
from window_rules import RULES, evaluate_window, observed_value


APP_ID = 0x414C5254  # ALRT
SCHEMA_VERSION = 1
SCHEMA = (
    """CREATE TABLE alerts (
        id INTEGER PRIMARY KEY, service TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL,
        first_breach_at REAL NOT NULL, fired_at REAL NOT NULL, recovered_at REAL,
        trigger_value REAL NOT NULL, threshold REAL NOT NULL, recovery_threshold REAL NOT NULL,
        score_at_open REAL NOT NULL CHECK (score_at_open > 0.7 AND score_at_open <= 1),
        trigger_evidence TEXT NOT NULL, recovery_value REAL, recovery_evidence TEXT,
        CHECK (first_breach_at <= fired_at AND (recovered_at IS NULL OR recovered_at >= fired_at)),
        CHECK ((recovered_at IS NULL) = (recovery_value IS NULL)
           AND (recovered_at IS NULL) = (recovery_evidence IS NULL)))""",
    "CREATE UNIQUE INDEX alerts_one_open ON alerts(service, rule_id) WHERE recovered_at IS NULL",
    "CREATE INDEX alerts_service_time ON alerts(service, fired_at)",
    """CREATE TABLE rule_states (
        service TEXT NOT NULL, rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL,
        phase TEXT NOT NULL CHECK (phase IN ('NORMAL','PENDING','FIRING','RECOVERING')),
        since REAL, last_sample_at REAL, last_evaluated_at REAL NOT NULL,
        last_fresh_evaluation REAL, interrupted_at REAL, last_window_end REAL,
        last_http_source_at REAL, last_request_source_at REAL,
        quality_reason TEXT, open_alert_id INTEGER REFERENCES alerts(id),
        PRIMARY KEY(service, rule_id),
        CHECK ((phase IN ('FIRING','RECOVERING')) = (open_alert_id IS NOT NULL)))""",
)
SAVE_STATE = """INSERT INTO rule_states
    (service, rule_id, rule_version, phase, since, last_sample_at, last_evaluated_at,
     last_fresh_evaluation, interrupted_at, last_window_end, last_http_source_at, last_request_source_at,
     quality_reason, open_alert_id)
    VALUES (:service, :rule_id, :rule_version, :phase, :since, :last_sample_at, :last_evaluated_at,
            :last_fresh_evaluation, :interrupted_at, :last_window_end, :last_http_source_at, :last_request_source_at,
            :quality_reason, :open_alert_id)
    ON CONFLICT(service, rule_id) DO UPDATE SET
        phase=excluded.phase, since=excluded.since, last_sample_at=excluded.last_sample_at,
        last_evaluated_at=excluded.last_evaluated_at, last_fresh_evaluation=excluded.last_fresh_evaluation,
        interrupted_at=excluded.interrupted_at, last_window_end=excluded.last_window_end,
        last_http_source_at=excluded.last_http_source_at, last_request_source_at=excluded.last_request_source_at,
        quality_reason=excluded.quality_reason, open_alert_id=excluded.open_alert_id"""


def _initialize(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if (app_id, version) == (APP_ID, SCHEMA_VERSION):
            return
        if app_id or version or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise ValueError("Expected a new file or a version 1 alert database")
        for statement in SCHEMA:
            db.execute(statement)
        db.execute(f"PRAGMA application_id={APP_ID}")
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _evidence(rule, row):
    return json.dumps({
        "artifact": row.get("evidence_artifact", "evidence.jsonl.gz"),
        "runId": row["runId"], "queryUtc": row["queryUtc"],
        "service.name": row["service.name"], "window_start": row["window_start"],
        "window_end": row["window_end"], "feature": rule.feature,
    }, separators=(",", ":"), allow_nan=False)


class AlertStore:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            _initialize(self.db)
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.db.close()

    def process_window(self, row):
        """Commit all rules for one Phase 3.3 window; return only committed transitions."""
        service = row["service.name"]
        if service not in SERVICES:
            raise ValueError("Unknown business service")
        query = unix(row["queryUtc"])
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            changes = self._advance(service, query, row)
        return changes

    def interrupt(self, query_utc):
        """A failed platform query interrupts every rule without closing any alert."""
        query = unix(query_utc)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for service in SERVICES:
                self._advance(service, query, None)

    def _advance(self, service, query, row):
        saved = {item["rule_id"]: item for item in self.db.execute(
            "SELECT * FROM rule_states WHERE service=?", (service,))}
        changes = []
        for rule in RULES:
            checkpoint = saved.get(rule.code)
            state = AvailabilityState()
            alert_id = window_end = None
            if checkpoint is not None:
                if checkpoint["rule_version"] != rule.version:
                    raise ValueError(f"Unsupported stored version of {rule.code}")
                window_end = checkpoint["last_window_end"]
                if (query <= checkpoint["last_evaluated_at"] or
                        (row is not None and window_end is not None and row["evaluation_time"] <= window_end)):
                    continue
                state = AvailabilityState(**{f.name: checkpoint[f.name] for f in fields(AvailabilityState)})
                alert_id = checkpoint["open_alert_id"]
            if row is None:
                decision = evaluate_availability(state, evaluated_at=query, up=None, sample_at=None,
                                                 quality_reason="COLLECTOR_QUERY_FAILED", config=rule.config)
            else:
                decision = evaluate_window(rule, state, row)
                window_end = row["evaluation_time"]
            if decision.opened or decision.recovered:
                change = self._write_transition(rule, row, state, decision, alert_id)
                changes.append(change)
                alert_id = change["id"] if decision.opened else None
            self.db.execute(SAVE_STATE, {
                **asdict(decision.state), "service": service, "rule_id": rule.code,
                "rule_version": rule.version, "open_alert_id": alert_id,
                "last_window_end": window_end, "quality_reason": decision.quality_reason,
            })
        return changes

    def _write_transition(self, rule, row, previous, decision, alert_id):
        service = row["service.name"]
        observed_at = decision.state.last_sample_at
        value = observed_value(rule, row)
        evidence = _evidence(rule, row)
        if decision.opened:
            threshold = rule.threshold
            first = previous.since if previous.since is not None else observed_at
            cursor = self.db.execute(
                """INSERT INTO alerts (service,rule_id,rule_version,first_breach_at,fired_at,
                   trigger_value,threshold,recovery_threshold,score_at_open,trigger_evidence)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (service, rule.code, rule.version, first, observed_at, value, threshold,
                 rule.recovery_threshold, decision.eligible_score, evidence))
            alert_id = cursor.lastrowid
            transition = "OPENED"
        else:
            threshold = rule.recovery_threshold
            cursor = self.db.execute(
                """UPDATE alerts SET recovered_at=?, recovery_value=?, recovery_evidence=?
                   WHERE id=? AND service=? AND rule_id=? AND recovered_at IS NULL""",
                (observed_at, value, evidence, alert_id, service, rule.code))
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError("Missing open alert for recovering checkpoint")
            transition = "RECOVERED"
        return {"transition": transition, "id": alert_id, "service": service, "rule_id": rule.code,
                "observed_at": observed_at, "value": value, "threshold": threshold}
