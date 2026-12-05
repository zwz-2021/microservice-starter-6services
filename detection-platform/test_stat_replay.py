"""Check statistical replay through verified six-service batches and the public CLI."""
import gzip
import json
from pathlib import Path
import shutil
from statistics import mean, median, stdev
import subprocess
import sys

import pytest

from feature_batch import EVIDENCE, package
from feature_capture import utc
from stat_replay import METRIC, replay_statistics
from test_feature_batch import PRODUCT, RUN, T, frame, labels


PLATFORM = Path(__file__).resolve().parent
ARCHIVE = PLATFORM.parent / "experiments/samples/phase33-20261129t110429z"
WARM_BATCH = PLATFORM.parent / "experiments/samples/phase35-product-20261129t120429z"


def measured(offset, query_offset=None, *, levels=((PRODUCT, 0.010), ("cart-service", 0.25))):
    item = frame(offset, query_offset=query_offset)
    for service, level in levels:
        raw = item["records"][service]["raw"]
        raw.update(request_rate=1, request_count_estimate=120,
                   p95_latency_seconds=level + (offset // 15 % 3) * 0.0005)
    return item


def write_batch(root, items, annotation, folder="batch"):
    frames = root / (folder + ".jsonl")
    with frames.open("w", encoding="utf-8") as out:
        for item in items:
            out.write(json.dumps(item) + "\n")
    directory = root / folder
    package(frames, annotation, directory)
    return directory


def test_pairs_use_isolated_services_and_only_prior_observed_telemetry(tmp_path):
    levels = {"user-service": 0.020, PRODUCT: 0.010, "inventory-service": 0.050,
              "cart-service": 0.250, "order-service": 0.120, "payment-service": 0.090}
    items = [measured(offset, levels=levels.items()) for offset in range(0, 496, 15)]
    for item in items:
        # Missing ancillary signals do not turn a valid P95 into zero or veto learning.
        item["records"][PRODUCT]["raw"]["cpu_usage"] = None
        item["logs"][PRODUCT].update(log_error_count=None, timeout_count=None, missing_reasons=["LOG_SOURCE_UNAVAILABLE"])
    items[-1]["records"][PRODUCT]["raw"]["p95_latency_seconds"] = 0.040
    annotate = labels(end=510)
    plain = write_batch(tmp_path, items, annotate)
    plain_rows = list(replay_statistics(plain, profile="short"))
    assert len(plain_rows) == 34 * 6
    product = [row for row in plain_rows if row["service.name"] == PRODUCT]
    for service, level in levels.items():
        ready = next(r for r in plain_rows if r["service.name"] == service and r["baseline_state"] == "READY")
        assert ready["request_count_estimate"] == 120 and ready["mad"]["center"] == pytest.approx(level + 0.0005)
        assert ready["zscore"]["center"] == pytest.approx(level + 16 * 0.0005 / 17)
    ready = next(row for row in product if row["baseline_state"] == "READY")
    assert ready["evaluation_time"] == T + 420
    assert ready["history_last"] == ready["evaluation_time"] - 180
    assert ready["history_first"] == T and ready["history_points"] == 17
    assert ready["mad"]["center"] == pytest.approx(0.0105)
    assert ready["log_error_count"] is None and ready["guards"] == []
    last = product[-1]
    assert last["value"] == 0.040 and last["mad"]["score"] == last["zscore"]["score"] == 1
    assert last["admission_reason"] == "STATISTICAL_ANOMALY"
    assert last["history_last"] <= last["evaluation_time"] - 180
    assert last["evidence_artifact"] == EVIDENCE and last["metric"] == METRIC

    changed = {**annotate, "loads": [], "faults": [{"experimentId": "retrospective",
               "services": [PRODUCT], "startUtc": utc(T), "endUtc": utc(T + 495)}]}
    relabeled = write_batch(tmp_path, items, changed, "relabeled")
    altered = list(replay_statistics(relabeled, services=[PRODUCT], profile="short"))
    assert [row.pop("labels") for row in altered] != [row.pop("labels") for row in product]
    assert altered == product


def test_traffic_observation_loss_and_query_failures_remain_distinct(tmp_path):
    low = measured(15)
    low["records"][PRODUCT]["raw"]["request_count_estimate"] = 99.99
    missing = measured(30)
    missing["records"][PRODUCT]["source_times"]["http_bucket"] = []
    intermittent = measured(75, query_offset=90)
    intermittent["logs"][PRODUCT]["log_error_count"] = 1
    items = [measured(0), measured(0, query_offset=5), low, missing, measured(45),
             {"runId": RUN, "queryUtc": utc(T + 60), "platformFault": "HTTP_ERROR"},
             measured(60, query_offset=75), intermittent]
    archive = write_batch(tmp_path, items, labels())
    rows = list(replay_statistics(archive, services=[PRODUCT]))
    assert [r["evaluation_time"] for r in rows] == [T + i for i in (0, 15, 30, 45, 60, 75)]
    assert rows[1]["input_reason"] == "LOW_TRAFFIC" and rows[1]["raw_value"] > 0
    assert rows[2]["input_reason"] == "MISSING_SOURCE_HTTP_BUCKET"
    assert rows[1]["value"] is rows[2]["value"] is None
    after = rows[4]
    assert after["platform_fault"] == {"queryUtc": utc(T + 60), "cause": "HTTP_ERROR"}
    assert after["input_reason"] == "SAMPLE_BEFORE_INTERRUPTION" and after["admission_reason"] == "COLLECTOR_QUERY_FAILED"
    assert after["mad"]["score"] is after["zscore"]["score"] is None
    assert "OBSERVED_LOG_ERRORS" in rows[5]["guards"] and rows[5]["value"] is not None


def test_rule_fault_freezes_existing_reference_but_keeps_observed_p95_score(tmp_path):
    items = [measured(offset) for offset in range(0, 541, 15)]
    for item in items[29:]:
        record = item["records"][PRODUCT]
        record["raw"].update(error_rate=0.10, error_count_estimate=12, errors_5xx_per_second=0.1)
        record["source_times"]["http_5xx"] = record["source_times"]["http_count"]
    batch = write_batch(tmp_path, items, labels(end=550))
    rows = list(replay_statistics(batch, services=[PRODUCT], profile="short"))
    assert rows[28]["baseline_state"] == "READY"
    for row in rows[29:]:
        assert "HTTP_5XX_HIGH" in row["guards"]
        assert row["baseline_state"] == "FROZEN"
        assert row["mad"]["score"] is not None and row["zscore"]["score"] is not None
        assert row["baseline_at"] == rows[28]["baseline_at"]
    assert rows[-1]["rules"]["HTTP_5XX_HIGH"] == "FIRING"


def test_lost_histogram_freezes_immediately_but_measured_low_traffic_is_only_an_input_gate(tmp_path):
    items = [measured(offset) for offset in range(0, 541, 15)]
    for idx in range(29, 33):
        items[idx]["records"][PRODUCT]["raw"]["request_count_estimate"] = 30
        items[idx]["records"][PRODUCT]["source_times"]["http_bucket"] = []
    items[34]["records"][PRODUCT]["source_times"]["http_bucket"] = []
    batch = write_batch(tmp_path, items, labels(end=550))
    rows = list(replay_statistics(batch, services=[PRODUCT], profile="short"))
    for row in rows[29:33]:
        assert row["reason"] == "LOW_TRAFFIC" and row["guards"] == []
    assert rows[33]["guards"] == [] and rows[33]["baseline_state"] == "READY"
    failed = rows[34]
    assert failed["reason"] == failed["admission_reason"] == "MISSING_SOURCE_HTTP_BUCKET"
    assert (failed["baseline_state"], failed["history_last"]) == ("FROZEN", rows[33]["history_last"])
    assert "OBSERVATION_GAP" not in rows[35]["guards"]


@pytest.mark.parametrize("independent_bucket_loss", [False, True])
def test_rolling_scrape_failure_expires_one_http_support_after_the_causal_scrape(tmp_path, independent_bucket_loss):
    items = [measured(offset) for offset in range(0, 616, 15)]
    failed = {T + offset for offset in (435, 450, 465)}
    last_down = max(failed)
    for item in items:
        record = item["records"][PRODUCT]
        if item["t"] in failed:
            record["raw"]["availability"] = 0
        for scrape in record["scrapes"]:
            if scrape[0] in failed:
                scrape[1] = 0
        for name in ("http_count", "http_bucket", "http_sum"):
            record["source_times"][name] = [at for at in record["source_times"][name] if at not in failed]
        if independent_bucket_loss and item["t"] == T + 525:
            record["source_times"]["http_bucket"] = []
    batch = write_batch(tmp_path, items, {**labels(end=620), "reviewedUtc": utc(T + 900)})
    rows = list(replay_statistics(batch, services=[PRODUCT], profile="short"))
    assert rows[28]["baseline_state"] == "READY"
    assert rows[32]["input_reason"] == "INSUFFICIENT_SCRAPE_COVERAGE"
    assert rows[32]["rules"]["TARGET_SCRAPE_FAILED"] == "RECOVERING"
    for row in rows[31:39]:
        latest_cause = T + 525 if independent_bucket_loss and row["evaluation_time"] >= T + 525 else last_down
        assert row["baseline_state"] == "FROZEN" and row["last_fault_at"] == latest_cause
        assert "SCRAPE_FAILURE_IN_WINDOW" in row["guards"]
    clean = rows[39]
    assert clean["evaluation_time"] == last_down + 120 and clean["guards"] == []
    if independent_bucket_loss:
        assert clean["baseline_state"] == "FROZEN" and clean["admission_reason"] == "AGGREGATION_TAIL"
    else:
        assert clean["baseline_state"] == "RECOVERING" and clean["stable_since"] == last_down + 120


@pytest.mark.parametrize(("last_bucket_age", "poll_lag", "reason"), [
    (20, 0, "SOURCE_TIME_MISMATCH"), (27, 20, "STALE_SOURCE"),
])
def test_rejects_old_or_misaligned_underlying_sources_even_when_recorded_p95_is_valid(
        tmp_path, last_bucket_age, poll_lag, reason):
    item = measured(0, query_offset=poll_lag)
    item["records"][PRODUCT]["source_times"]["http_bucket"] = [
        T - last_bucket_age - 15 * offset for offset in reversed(range(7))]
    batch = write_batch(tmp_path, [item], labels())
    row, = replay_statistics(batch, services=[PRODUCT])
    assert row["raw_value"] == 0.010 and row["request_count_estimate"] == 120
    assert row["source_time"] == T - last_bucket_age
    assert row["input_reason"] == row["reason"] == reason
    assert row["value"] is row["mad"]["score"] is row["zscore"]["score"] is None


def test_public_cli_real_capture_and_integrity_check_before_output(tmp_path):
    report = tmp_path / "product.jsonl"
    cli = [sys.executable, str(PLATFORM / "stat_replay.py")]
    result = subprocess.run([*cli, str(ARCHIVE), "--service", PRODUCT, "--output", str(report)],
                            capture_output=True, timeout=45)
    assert result.returncode == 0, result.stderr
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 47 and {r["service.name"] for r in rows} == {PRODUCT}
    assert all(r["profile"] == "default" and r["policy_version"] == "p95_stat_v1"
               and r["window_seconds"] == 1800 and r["gap_seconds"] == 180 for r in rows)
    assert all(r["mad"]["score"] is None and r["zscore"]["score"] is None and r["reason"] for r in rows)
    assert any(r["value"] is not None and r["request_count_estimate"] >= 100 for r in rows)
    assert any(r["labels"]["load"] == "medium->high" for r in rows)
    damaged = tmp_path / "damaged"
    shutil.copytree(ARCHIVE, damaged)
    with (damaged / EVIDENCE).open("ab") as archive:
        archive.write(b"damaged")
    out = tmp_path / "invalid.jsonl"
    failed = subprocess.run([*cli, str(damaged), "--output", str(out)], capture_output=True, timeout=45)
    assert failed.returncode != 0 and b"Checksum mismatch" in failed.stderr
    assert not out.exists()


def test_default_ready_pair_recomputes_from_real_historical_product_p95():
    ready = next(row for row in replay_statistics(WARM_BATCH, services=[PRODUCT])
                 if row["baseline_state"] == "READY")
    first, last = ready["history_first"], ready["history_last"]
    assert ready["coverage"] >= 0.8 and last - first >= 1440
    assert ready["evaluation_time"] - 1980 < first <= last <= ready["evaluation_time"] - 180
    # These bounds in the archived warm-up contain a continuous healthy segment.
    # Read the original recording values independently of the statistical scorer.
    observed = {}
    with gzip.open(WARM_BATCH / EVIDENCE, "rb") as frames:
        for frame in map(json.loads, frames):
            t = frame.get("t")
            if t is not None and first <= t <= last:
                raw = frame["records"][PRODUCT]["raw"]
                assert raw["request_count_estimate"] >= 100 and raw["availability"] == 1
                observed.setdefault(t, raw[METRIC])
    values = list(observed.values())
    assert len(values) == ready["history_points"] >= 96
    center = median(values)
    assert ready["mad"]["center"] == pytest.approx(center)
    assert ready["mad"]["dispersion"] == pytest.approx(median(abs(v - center) for v in values))
    assert ready["zscore"]["center"] == pytest.approx(mean(values))
    assert ready["zscore"]["dispersion"] == pytest.approx(stdev(values))
    assert ready["mad"]["score"] is not None and ready["zscore"]["score"] is not None
