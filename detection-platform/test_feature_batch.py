"""Exercise six-service batch capture, labeling, packaging and offline replay."""
import gzip
import json
import sqlite3

import pytest

import feature_capture
from availability_source import PrometheusQueryError
from feature_batch import EVIDENCE, SAMPLES, _summary, derive, package, replay, window_labels
from feature_capture import utc
from metrics_snapshot import SERVICES
from test_feature_window import T, logs, source


RUN = "feature-batch-test"
PRODUCT = "product-service"
PAYMENT = "payment-service"


def load(name, start, end):
    counts = {s: 10 for s in SERVICES}
    return {"load": name, "startUtc": utc(T + start), "endUtc": utc(T + end),
            "requestsByService": counts, "requests": 60, "successes": 60}


def labels(end=200):
    return {"runId": RUN, "services": list(SERVICES), "startUtc": utc(T - 240),
            "endUtc": utc(T + end), "reviewedUtc": utc(T + 600),
            "loads": [load("low", -240, 0), load("medium", 0, end)], "faults": [], "recoveries": []}


def frame(offset, query_offset=None):
    t = T + offset
    return {"runId": RUN, "queryUtc": utc(T + (offset if query_offset is None else query_offset)),
            "t": t, "records": {s: source(t, 2 if s == PAYMENT else 50) for s in SERVICES},
            "logs": {s: logs(t, s) for s in SERVICES}}


def test_capture_reads_logs_at_actual_record_time_and_keeps_service_local_errors(monkeypatch):
    raw = frame(0)["records"]
    calls = []

    def fetch(url, query):
        assert query == T + 8
        return T, raw

    def read(path, service, start, end):
        calls.append((service, start, end))
        if service == PAYMENT:
            raise sqlite3.OperationalError("test log source unavailable")
        return logs(T, service)

    monkeypatch.setattr(feature_capture, "fetch_feature_round", fetch)
    monkeypatch.setattr(feature_capture, "read_log_window", read)
    captured = feature_capture.capture_round(RUN, "unused", "unused", T + 8)
    assert captured["queryUtc"] == utc(T + 8) and captured["t"] == T
    assert captured["records"] == raw
    assert calls == [(s, utc(T - 120), utc(T)) for s in SERVICES]
    assert captured["logs"][PAYMENT]["missing_reasons"] == ["LOG_DATABASE_UNAVAILABLE"]
    assert captured["logs"][PRODUCT] == logs(T, PRODUCT)

    def unavailable(url, query):
        raise PrometheusQueryError("TRANSPORT_ERROR")

    monkeypatch.setattr(feature_capture, "fetch_feature_round", unavailable)
    failed = feature_capture.capture_round(RUN, "unused", "unused", T + 23)
    assert failed["platformFault"] == "TRANSPORT_ERROR"
    assert "records" not in failed and "logs" not in failed and len(calls) == 6


def test_package_replays_offline_without_double_counting_duplicates_or_gaps(tmp_path):
    last = frame(75)
    frames = [frame(0), frame(0, 15),
              {"runId": RUN, "queryUtc": utc(T + 30), "platformFault": "HTTP_ERROR"},
              frame(60), last]
    input_path = tmp_path / "frames.jsonl"
    input_path.write_text("".join(json.dumps(item) + "\n" for item in frames), encoding="utf-8")
    target = tmp_path / "batch"
    summary = package(input_path, labels(end=70), target)
    assert summary["rounds"] == 5 and summary["platformFaults"] == 1
    assert summary["repeatedOrOldEvaluations"] == 1
    assert summary["queryGaps"] == summary["recordingGaps"] == 1
    assert all(totals["windows"] == 3 for totals in summary["byService"].values())
    assert summary["byService"][PAYMENT]["validCore4"] == 0
    assert summary["byService"][PAYMENT]["below50"] == 3
    assert summary["byLoadService"]["low->medium"][PRODUCT]["validCore4"] == 2
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["endUtc"] == last["queryUtc"]
    with gzip.open(target / SAMPLES, "rt", encoding="utf-8") as stream:
        product = [row for line in stream if (row := json.loads(line))["service.name"] == PRODUCT]
    assert [row["evaluation_time"] for row in product] == [T, T + 60, T + 75]
    assert product[0]["normal_eligible"]
    assert all(not row["normal_eligible"] and "COLLECTION_GAP_IN_SUPPORT" in row["admission_reasons"]
               for row in product[1:])
    input_path.unlink()
    assert replay(target) == replay(target) == summary


@pytest.mark.parametrize("archive", [EVIDENCE, SAMPLES])
def test_replay_rejects_damaged_archive(tmp_path, archive):
    frames = tmp_path / "frames.jsonl"
    frames.write_text(json.dumps(frame(0)) + "\n", encoding="utf-8")
    target = tmp_path / "batch"
    package(frames, labels(), target)
    with (target / archive).open("ab") as stream:
        stream.write(b"damaged")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        replay(target)


def test_point_at_fault_start_is_in_support_and_affected_service_is_preserved():
    batch = labels()
    segment = {"experimentId": "controlled-test", "services": [PRODUCT],
               "startUtc": utc(T), "endUtc": utc(T + 15)}
    batch["faults"] = [segment]
    batch["recoveries"] = [{**segment, "startUtc": utc(T + 15), "endUtc": utc(T + 30)}]
    rows = list(derive([frame(0), frame(15)], batch, "none", _summary()))
    assert all(not row["normal_eligible"] for row in rows)
    for row in rows:
        annotation = row["labels"]
        affected = row["service.name"] == PRODUCT
        assert annotation["faults"] == (["controlled-test"] if affected else [])
        assert "FAULT_IN_SUPPORT" in annotation["exclusions"]
        during_recovery = row["evaluation_time"] == T + 15
        assert annotation["recoveries"] == (["controlled-test"] if affected and during_recovery else [])
        assert ("RECOVERY_IN_SUPPORT" in annotation["exclusions"]) == during_recovery
    trailing = window_labels(batch, T + 135, PRODUCT)
    assert trailing["faults"] == [] and trailing["recoveries"] == ["controlled-test"]
    assert not window_labels(batch, T + 150, PRODUCT)["recoveries"]


def test_normal_load_switch_maturity_and_service_specific_business_evidence():
    batch = labels(end=60)
    assert window_labels(batch, T - 1, PRODUCT)["load"] == "low"
    assert window_labels(batch, T, PRODUCT)["load"] == "low->medium"
    batch["reviewedUtc"] = utc(T + 179.999)
    rows = list(derive([frame(0)], batch, "none", _summary()))
    assert all("LABEL_NOT_MATURE" in row["admission_reasons"] and not row["normal_eligible"] for row in rows)
    batch["reviewedUtc"] = utc(T + 180)
    for segment in batch["loads"]:
        segment["requestsByService"][PRODUCT] += segment["requestsByService"][PAYMENT]
        segment["requestsByService"][PAYMENT] = 0
    observations = frame(0)
    observations["records"][PAYMENT] = source(T, 50)
    rows = {r["service.name"]: r for r in derive([observations], batch, "none", _summary())}
    assert rows[PRODUCT]["normal_eligible"]
    assert rows[PAYMENT]["valid_core4"] and not rows[PAYMENT]["normal_eligible"]
    assert "SERVICE_TRAFFIC_UNCONFIRMED" in rows[PAYMENT]["admission_reasons"]


def test_missing_and_stale_display_values_cannot_open_close_or_train():
    frames = []
    # Two failed scrapes, then missing data; later a complete failure streak.
    # Recovery is interrupted by an old scrape before fresh observations return.
    timeline = [0, 0, "missing", 0, 0, 0, 1, 1, "stale", 1, 1, 1]
    for i, signal in enumerate(timeline):
        row = frame(15 * i)
        record = row["records"][PRODUCT]
        if signal == "missing":
            record.update(scrapes=[], scrape_reason="TARGET_MISSING")
        elif signal == "stale":
            record["scrapes"] = [[row["t"] - 60, 1]]
        else:
            record["raw"]["availability"] = signal
            record["scrapes"][-1][1] = signal
        frames.append(row)
    product = [r for r in derive(frames, labels(), "previous", _summary()) if r["service.name"] == PRODUCT]
    assert [i for i, row in enumerate(product) if row["availability_rule"]["opened"]] == [5]
    assert [i for i, row in enumerate(product) if row["availability_rule"]["recovered"]] == [11]
    for i, expected, phase in [(2, 0, "NORMAL"), (8, 1, "FIRING")]:
        row = product[i]
        up = row["features"]["availability"]
        assert up["value"] is None and up["display_value"] == expected and up["fill_method"] == "previous"
        assert row["availability_rule"]["state"] == phase and row["availability_rule"]["eligible_score"] is None
        assert not row["normal_eligible"] and "AVAILABILITY_NOT_CONFIRMED_NORMAL" in row["admission_reasons"]
