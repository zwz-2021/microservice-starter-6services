"""Exercise the split policy on capture evidence, including exact support boundaries."""
import hashlib
import json

import pytest

import product_if_data
from feature_batch import EVIDENCE, SAMPLES, package
from feature_capture import unix, utc
from product_if_data import prepare_splits
from metrics_snapshot import SERVICES
from test_feature_batch import PRODUCT, RUN, T, frame, labels, load


def write_plan(path, plan):
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def pin_manifest(path):
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def capture(tmp_path, *, change=None, annotation=None):
    frames = [frame(offset, offset + 8) for offset in range(0, 721, 15)]
    if change:
        change(frames)
    archive = tmp_path / "frames.jsonl"
    archive.write_text("".join(json.dumps(item) + "\n" for item in frames), encoding="utf-8")
    batch = labels(end=740)
    batch.update(reviewedUtc=utc(T + 1000), loads=[load("normal", -240, 740)])
    if annotation:
        annotation(batch)
    package(archive, batch, tmp_path / RUN)
    limits = [-240, 180, 360, 540, 740]
    segments = [{"role": role, "startUtc": utc(T + limits[i]), "endUtc": utc(T + limits[i + 1])}
                for i, role in enumerate(product_if_data.ROLES)]
    plan = {"schemaVersion": 1, "batches": [{"runId": RUN, "manifestSha256": pin_manifest(
        tmp_path / RUN / "manifest.json"), "segments": segments}]}
    return write_plan(tmp_path / "plan.json", plan), plan


def test_time_plan_precedes_construction_and_uses_recording_clock(tmp_path, monkeypatch):
    path, _ = capture(tmp_path)
    generated = []
    original = product_if_data.build_feature_window

    def spy(service, t, *args, **kwargs):
        generated.append(t - T)
        return original(service, t, *args, **kwargs)

    monkeypatch.setattr(product_if_data, "build_feature_window", spy)
    rows, audit = prepare_splits(path, tmp_path)
    assert 180 in generated  # observation query was 8s into the next partition
    assert set(range(195, 300, 15)).isdisjoint(generated)
    assert 300 in generated  # support (180,300] touches the boundary exactly
    assert [unix(row["endUtc"]) - T for row in rows["fit"]] == [0, 120]
    assert [unix(row["endUtc"]) - T for row in rows["calibration"]] == list(range(300, 361, 15))
    assert rows["fit"][0]["vector"] == [50 / 120, 0.09, 0.0, 0.3]
    assert audit["roles"]["fit"]["eligible"] == 13
    assert audit["roles"]["fit"]["nonOverlappingBlocks"] == 2
    assert audit["roles"]["fit"]["exclusions"] == {"FIT_STRIDE": 11}
    assert audit["roles"]["release_validation"]["nonOverlappingBlocks"] == 1
    assert audit["roles"]["release_validation"]["exclusions"] == {"CROSS_BOUNDARY_SUPPORT": 7}
    supports = [(role, unix(r["startUtc"]), unix(r["endUtc"])) for role, items in rows.items() for r in items]
    assert all(a == b or left2 >= end1 or left1 >= end2
               for a, left1, end1 in supports for b, left2, end2 in supports)


def test_direct_batch_directory_mapping_matches_root(tmp_path):
    path, _ = capture(tmp_path)
    expected = prepare_splits(path, tmp_path)
    alternate = tmp_path / "separate-storage"
    (tmp_path / RUN).rename(alternate)
    assert prepare_splits(path, {RUN: alternate}) == expected


@pytest.mark.parametrize("service", SERVICES)
def test_service_specific_vectors_never_reuse_product_observations(tmp_path, service):
    def change(frames):
        for item in frames:
            for index, name in enumerate(SERVICES):
                raw = item["records"][name]["raw"]
                raw.update(request_rate=index + 1.0, request_count_estimate=120 * (index + 1),
                           p95_latency_seconds=0.05 + index * 0.01)

    path, _ = capture(tmp_path, change=change)
    rows, _ = prepare_splits(path, tmp_path, service=service)
    index = SERVICES.index(service)
    assert rows["fit"][0]["vector"] == [index + 1.0, 0.05 + index * 0.01, 0.0, 0.3]


def test_daily_audit_can_report_empty_test_without_weakening_original_gate(tmp_path):
    path, plan = capture(tmp_path)
    plan["updateAsOfUtc"] = utc(T + 1000)
    write_plan(path, plan)
    with pytest.raises(ValueError, match="No eligible"):
        prepare_splits(path, tmp_path, service="payment-service")
    rows, audit = prepare_splits(path, tmp_path, service="payment-service", allow_empty_test=True)
    assert all(not values for values in rows.values())
    assert audit["roles"]["test"]["nonOverlappingBlocks"] == 0
    assert audit["roles"]["test"]["exclusions"]["LOW_TRAFFIC"] > 0


def test_unknown_service_is_rejected_before_reading_sources(tmp_path):
    with pytest.raises(ValueError, match="six business services"):
        prepare_splits(tmp_path / "absent.json", tmp_path, service="gateway")


@pytest.mark.parametrize(("offset", "first_fit"), [(0, 0), (0.000001, 15)])
def test_daily_update_checks_entire_support_at_inclusive_24h_boundary(tmp_path, offset, first_fit):
    path, plan = capture(tmp_path)
    plan["updateAsOfUtc"] = utc(T - 120 + 24 * 3600 + offset)
    rows, audit = prepare_splits(write_plan(path, plan), tmp_path)
    assert audit["updateAsOfUtc"] == plan["updateAsOfUtc"]
    assert unix(rows["fit"][0]["endUtc"]) == T + first_fit
    assert ("UPDATE_SUPPORT_BEFORE_24H" in audit["windows"][0]["reasons"]) == bool(offset)


@pytest.mark.parametrize(("age", "last_release"), [(180, 705), (179.999999, 690)])
def test_daily_update_accepts_exact_maturity_and_review_time(tmp_path, age, last_release):
    as_of = utc(T + 705 + age)
    path, plan = capture(tmp_path, annotation=lambda batch: batch.update(reviewedUtc=as_of))
    # Put the daily validation segment at the end of this fixture's timeline.
    segments = plan["batches"][0]["segments"]
    segments[-2]["role"], segments[-1]["role"] = "test", "release_validation"
    plan["updateAsOfUtc"] = as_of
    rows, audit = prepare_splits(write_plan(path, plan), tmp_path)
    assert unix(rows["release_validation"][-1]["endUtc"]) == T + last_release
    edge = next(w for w in audit["windows"] if unix(w["endUtc"]) == T + 705)
    assert ("UPDATE_LABEL_NOT_MATURE" in edge["reasons"]) == (age < 180)
    assert "UPDATE_REVIEW_AFTER_AS_OF" not in edge["reasons"]


@pytest.mark.parametrize(("as_of", "reason"), [
    (T + 999.999999, "UPDATE_REVIEW_AFTER_AS_OF"),
    (T + 2 * 24 * 3600, "UPDATE_SUPPORT_BEFORE_24H"),
])
def test_daily_rejects_update_roles_with_audit_and_preserves_frozen_test(tmp_path, as_of, reason):
    path, plan = capture(tmp_path)
    original, original_audit = prepare_splits(path, tmp_path)
    plan["updateAsOfUtc"] = utc(as_of)
    rows, audit = prepare_splits(write_plan(path, plan), tmp_path)
    for role in ("fit", "calibration", "release_validation"):
        stats = audit["roles"][role]
        assert rows[role] == [] and stats["nonOverlappingBlocks"] == 0
        assert stats["exclusions"][reason] == stats["windows"]
        assert all(reason in w["reasons"] for w in audit["windows"] if w["role"] == role)
    assert rows["test"] == original["test"] and audit["roles"]["test"] == original_audit["roles"]["test"]


def test_load_block_counts_use_one_greedy_clock_across_load_transitions(tmp_path):
    def annotation(batch):
        batch["loads"] = [load("low", -240, 45), load("medium", 45, 315), load("high", 315, 740)]

    path, _ = capture(tmp_path, annotation=annotation)
    _, audit = prepare_splits(path, tmp_path)
    roles = audit["roles"]
    assert roles["fit"]["nonOverlappingBlocksByLoad"] == {"low": 1, "low->medium": 1}
    assert roles["calibration"]["byLoad"] == {"medium": 1, "medium->high": 4}
    assert roles["calibration"]["nonOverlappingBlocksByLoad"] == {"medium": 1}
    for stats in roles.values():
        assert sum(stats["nonOverlappingBlocksByLoad"].values()) == stats["nonOverlappingBlocks"]


def test_support_excludes_startup_tail_stale_labels_bad_quality_and_rules(tmp_path):
    def change(frames):
        frames[21]["records"][PRODUCT]["raw"]["cpu_usage"] = 0.94  # t=315, within calibration
        frames[22]["records"][PRODUCT]["raw"]["request_count_estimate"] = 10

    def annotation(batch):
        batch["reviewedUtc"] = utc(T + 890)

    path, plan = capture(tmp_path, change=change, annotation=annotation)
    plan["batches"][0]["exclusions"] = [
        {"startUtc": utc(T - 240), "endUtc": utc(T), "reason": "STARTUP_WARMUP"}]
    rows, audit = prepare_splits(write_plan(path, plan), tmp_path)
    reasons = {unix(w["endUtc"]) - T: w["reasons"] for w in audit["windows"]}
    assert "STARTUP_WARMUP" in reasons[105] and "STARTUP_WARMUP" not in reasons[120]
    assert [unix(row["endUtc"]) - T for row in rows["fit"]] == [120]
    assert "PROCESS_CPU_HIGH_PENDING" in reasons[315]
    assert "LOW_TRAFFIC" in reasons[330]
    assert "LABEL_NOT_MATURE" in reasons[720]


def test_firing_rule_recovers_continuously_across_split_and_failed_poll(tmp_path):
    def change(frames):
        # The rule fires at 195. The first full calibration window ends at 300.
        for offset in range(135, 211, 15):
            frames[offset // 15]["records"][PRODUCT]["raw"]["p95_latency_seconds"] = 1.4
        frames[15] = {"runId": RUN, "queryUtc": utc(T + 233), "platformFault": "HTTP_ERROR"}

    path, _ = capture(tmp_path, change=change)
    rows, audit = prepare_splits(path, tmp_path)
    reasons = {unix(w["endUtc"]) - T: w["reasons"] for w in audit["windows"]}
    assert "HTTP_P95_HIGH_FIRING" in reasons[195]
    assert "HTTP_P95_HIGH_RECOVERING" in reasons[300] and "HTTP_P95_HIGH_RECOVERING" in reasons[345]
    assert reasons[360] == []
    assert [unix(row["endUtc"]) - T for row in rows["calibration"]] == [360]


def test_first_complete_window_cannot_reuse_a_source_seen_in_split_warmup(tmp_path):
    def change(frames):
        # CPU still exposes the very same scrape as in the rejected t=285 window.
        frames[20]["records"][PRODUCT]["source_times"]["cpu"] = [T + 285]

    path, _ = capture(tmp_path, change=change)
    rows, audit = prepare_splits(path, tmp_path)
    first = next(w for w in audit["windows"] if unix(w["endUtc"]) == T + 300)
    assert first["queryUtc"] == utc(T + 308)
    assert not first["selected"] and "DUPLICATE_SOURCE" in first["reasons"]
    post_gap = next(w for w in audit["windows"] if unix(w["endUtc"]) == T + 315)
    assert "PROCESS_CPU_HIGH_OBSERVATION_GAP" in post_gap["reasons"]
    assert unix(rows["calibration"][0]["endUtc"]) == T + 330


@pytest.mark.parametrize(("family", "field"), [
    ("http_bucket", "p95_latency_seconds"), ("http_count", "request_rate"),
    ("http_count", "request_count_estimate"), ("http_5xx", "error_rate"), ("cpu", "cpu_usage"),
])
def test_uses_query_clock_for_underlying_core_and_volume_sources(tmp_path, family, field):
    def change(frames):
        for item in frames:
            item["queryUtc"] = utc(item["t"] + 20)
        # Maintain ascending scrape watermarks. At t=300, the rule clock is
        # only 26s ahead of its source, but the query is 46s ahead.
        for offset, lag in [(270, 10), (285, 20), (300, 26)]:
            t = T + offset
            frames[offset // 15]["records"][PRODUCT]["source_times"][family] = [
                t - lag - i * 15 for i in reversed(range(7))]

    path, _ = capture(tmp_path, change=change)
    _, audit = prepare_splits(path, tmp_path)
    window = next(w for w in audit["windows"] if unix(w["endUtc"]) == T + 300)
    assert f"STALE_QUERY_SOURCE_{field.upper()}" in window["reasons"]
    assert window["queryUtc"] == utc(T + 320) and not window["selected"]


@pytest.mark.parametrize("fault", ["platform", "missing_round"])
def test_capture_interruption_in_split_warmup_vetoes_later_overlapping_support(tmp_path, fault):
    def change(frames):
        if fault == "platform":
            frames[13] = {"runId": RUN, "queryUtc": utc(T + 203), "platformFault": "HTTP_ERROR"}
        else:
            frames.pop(13)

    path, _ = capture(tmp_path, change=change)
    rows, audit = prepare_splits(path, tmp_path)
    reasons = {unix(w["endUtc"]) - T: w["reasons"] for w in audit["windows"]}
    assert "COLLECTION_GAP_IN_SUPPORT" in reasons[300] and "COLLECTION_GAP_IN_SUPPORT" in reasons[315]
    expected = 330 if fault == "platform" else 345
    assert unix(rows["calibration"][0]["endUtc"]) == T + expected


@pytest.mark.parametrize("damaged", [EVIDENCE, SAMPLES, "manifest.json"])
def test_pinned_file_integrity(tmp_path, damaged):
    path, _ = capture(tmp_path)
    with (tmp_path / RUN / damaged).open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ValueError, match="checksum mismatch"):
        prepare_splits(path, tmp_path)


def test_manifest_digest_allows_crlf_checkouts(tmp_path):
    path, _ = capture(tmp_path)
    manifest = tmp_path / RUN / "manifest.json"
    manifest.write_bytes(manifest.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
    assert prepare_splits(path, tmp_path)[0]["test"]


@pytest.mark.parametrize("offset", [-1, 1])
def test_planned_intervals_must_cover_each_batch_once(tmp_path, offset):
    path, plan = capture(tmp_path)
    plan["batches"][0]["segments"][1]["startUtc"] = utc(T + 180 + offset)
    with pytest.raises(ValueError, match="contiguous"):
        prepare_splits(write_plan(path, plan), tmp_path)


@pytest.mark.parametrize("shift", [0, 1800])
def test_fault_run_must_stay_in_one_role_and_recovery_tail_is_excluded(tmp_path, shift):
    def annotation(batch):
        entry = {"services": [PRODUCT], "experimentId": "outage"}
        batch["faults"] = [{**entry, "startUtc": utc(T + 15), "endUtc": utc(T + 30)}]
        batch["recoveries"] = [{**entry, "startUtc": utc(T + 45), "endUtc": utc(T + 60)}]

    path, _ = capture(tmp_path, annotation=annotation)
    with pytest.raises(ValueError, match="whole batch"):
        prepare_splits(path, tmp_path)
    clean_root = tmp_path / "clean"
    clean_root.mkdir()
    clean_path, clean_plan = capture(clean_root)
    clean = clean_plan["batches"][0]
    # A dedicated run has its own run ID on disk and in every evidence frame.
    new_run = "fault-test"
    batch = json.loads((tmp_path / RUN / "manifest.json").read_bytes())
    batch["runId"] = new_run
    for label in [batch, *batch["loads"], *batch["faults"], *batch["recoveries"]]:
        for key in {"startUtc", "endUtc", "reviewedUtc"} & label.keys():
            label[key] = utc(unix(label[key]) + shift)
    frames = [frame(offset + shift, offset + shift + 8) for offset in range(0, 721, 15)]
    archive = clean_root / "fault.jsonl"
    archive.write_text("".join(json.dumps({**f, "runId": new_run}) + "\n" for f in frames), encoding="utf-8")
    package(archive, batch, clean_root / new_run)
    test = {"runId": new_run, "manifestSha256": pin_manifest(clean_root / new_run / "manifest.json"),
            "segments": [{"role": "test", "startUtc": batch["startUtc"], "endUtc": batch["endUtc"]}]}
    clean["segments"][-1].update(role="excluded", reason="STARTUP_BATCH")
    clean_plan["batches"].append(test)
    if not shift:
        with pytest.raises(ValueError, match="Overlapping batch times"):
            prepare_splits(write_plan(clean_path, clean_plan), clean_root)
        return
    _, audit = prepare_splits(write_plan(clean_path, clean_plan), clean_root)
    reasons = {unix(w["endUtc"]) - T - shift: w["reasons"] for w in audit["windows"] if w["runId"] == new_run}
    assert "FAULT_IN_SUPPORT" in reasons[15]
    assert "RECOVERY_UNCONFIRMED" in reasons[30]
    assert "RECOVERY_IN_SUPPORT" in reasons[165] and reasons[180] == []
    assert audit["roles"]["excluded"]["selected"] == 0
    assert audit["roles"]["excluded"]["exclusions"]["STARTUP_BATCH"] == 12
