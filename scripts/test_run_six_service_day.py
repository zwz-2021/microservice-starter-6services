"""Check role isolation and conservative review of one-day workload evidence."""
import copy
import json
from pathlib import Path
import runpy
import sqlite3

import pytest

RUNNER = runpy.run_path(str(Path(__file__).with_name("run-six-service-day.py")))
SERVICES = RUNNER["SERVICES"]
utc = RUNNER["utc"]
T = 1796500000


def test_roles_are_preserved_and_all_gaps_are_excluded():
    manifest = {"startUtc": utc(T), "endUtc": utc(T + 900), "loads": [
        {"role": "fit", "startUtc": utc(T + 10), "endUtc": utc(T + 70)},
        {"role": "fit", "startUtc": utc(T + 70), "endUtc": utc(T + 130)},
        {"role": "calibration", "startUtc": utc(T + 150), "endUtc": utc(T + 210)},
        {"role": "release_validation", "startUtc": utc(T + 210), "endUtc": utc(T + 270)},
        {"role": "test", "startUtc": utc(T + 270), "endUtc": utc(T + 330)}]}
    split = RUNNER["segments_for"](manifest)
    assert [r["role"] for r in split] == ["excluded", "fit", "excluded", "calibration", "release_validation", "test", "excluded"]
    assert split[1]["endUtc"] == utc(T + 130)
    assert all(a["endUtc"] == b["startUtc"] for a, b in zip(split, split[1:]))
    broken = copy.deepcopy(manifest)
    broken["loads"][1]["startUtc"] = utc(T + 60)
    with pytest.raises(ValueError, match="overlap"):
        RUNNER["segments_for"](broken)


def test_reconciliation_requires_each_service_route_and_exact_success_count(tmp_path):
    routes = {s: "/route" for s in SERVICES}
    (tmp_path / "fixture.json").write_text(json.dumps({"routesByService": routes}))
    db = sqlite3.connect(tmp_path / "logs.sqlite")
    db.execute("CREATE TABLE log_events(service,route,http_method,status,timestamp)")
    for service in SERVICES:
        db.execute("INSERT INTO log_events VALUES(?,?,?,?,?)",
                   (service, "/route", "GET", 200, RUNNER["normalize_timestamp"](utc(T + 10))))
        db.execute("INSERT INTO log_events VALUES(?,?,?,?,?)",
                   (service, "/actuator/health", "GET", 200, RUNNER["normalize_timestamp"](utc(T + 20))))
    db.commit()
    db.close()
    labels = {"loads": [{"startUtc": utc(T), "endUtc": utc(T + 60), "successes": 6,
                         "successesByService": {s: 1 for s in SERVICES}}]}
    assert RUNNER["reconcile"](tmp_path, labels)[0]["matched"]
    labels["loads"][0]["successesByService"]["payment-service"] = 2
    result = RUNNER["reconcile"](tmp_path, labels)
    assert not result[0]["matched"]
    assert labels["loads"][0]["successes"] == 0
    assert labels["loads"][0]["reviewReason"] == "BUSINESS_LOG_RECONCILIATION_FAILED"


def test_runtime_paths_cannot_target_existing_project_directories():
    with pytest.raises(ValueError):
        RUNNER["local_directory"](RUNNER["ROOT"])
    with pytest.raises(ValueError):
        RUNNER["local_directory"](RUNNER["ROOT"] / ".local" / ".." / "other")


def test_active_run_cannot_be_sealed_by_another_command(tmp_path):
    (tmp_path / "run-state.json").write_text(json.dumps({"state": "COLLECTING"}))
    with pytest.raises(ValueError, match="still active"):
        RUNNER["finalize"](tmp_path)
