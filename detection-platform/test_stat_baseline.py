"""Controlled-time regressions for strict admission, paired statistics and recovery."""
from dataclasses import replace
import json
import math
from statistics import stdev

import pytest

from stat_baseline import BaselinePolicy, BaselineSeries, MetricPolicy


DEFAULT = BaselinePolicy()
SHORT = BaselinePolicy(window_seconds=60, gap_seconds=15, min_points=4,
                       min_coverage=1, min_span_seconds=45, expiry_seconds=90,
                       recovery_seconds=30)
METRIC = MetricPolicy(scale_floor=1, min_effect=0.25)


def series(values, policy=SHORT, metric=METRIC):
    engine = BaselineSeries(metric, policy)
    for i, value in enumerate(values):
        engine.update(i * policy.cadence_seconds, value)
    return engine


def test_default_warming_requires_count_grid_coverage_span_and_mature_points():
    engine = BaselineSeries(METRIC)
    for t in range(0, 1620, 15):
        result = engine.update(t, 5)
        assert result["baseline_state"] == "WARMING" and result["mad"]["score"] is None
    assert result["history_points"] == 96 and result["coverage"] == 0.8
    assert result["span_seconds"] == 1425 and result["reason"] == "BASELINE_WARMING"
    first = engine.update(1620, 5)
    assert first["baseline_state"] == "READY" and first["history_last"] == 1440
    assert first["baseline_at"] == 1620 and first["history_points"] == 97
    assert first["mad"]["score"] == first["zscore"]["score"] == 0


def test_closed_maturity_open_lower_bound_and_current_point_is_scored_before_enqueue():
    engine = series([1, 2, 3, 4])
    before = engine.update(59, 10)
    assert before["history_last"] == 30 and before["reason"] == "BASELINE_WARMING"
    first = engine.update(60, 4)
    assert (first["history_first"], first["history_last"], first["history_points"]) == (0, 45, 4)
    assert first["mad"]["center"] == first["zscore"]["center"] == 2.5
    second = engine.update(75, 100)
    assert (second["history_first"], second["history_last"]) == (15, 60)
    assert second["mad"]["center"] == 3.5 and second["zscore"]["center"] == 3.25
    assert second["admission_reason"] == "STATISTICAL_ANOMALY" and not engine.pending


def test_both_methods_use_same_contaminated_history_and_zscore_uses_sample_stddev():
    values = [10, 10, 10, 30]
    result = series(values).update(60, 14)
    assert result["history_points"] == 4
    mad, z = result["mad"], result["zscore"]
    assert mad["center"] == 10 and mad["dispersion"] == 0 and mad["scale"] == 1
    assert mad["deviation"] == 4 and mad["score"] == pytest.approx(0.76)
    assert z["center"] == 15 and z["scale"] == z["dispersion"] == stdev(values) == 10
    assert z["deviation"] == z["score"] == 0
    assert result["admission_reason"] == "STATISTICAL_ANOMALY"


def test_scaled_mad_is_applied_once_and_deviation_uses_effect_floor_and_direction():
    values = [1, 2, 3, 4]
    row = series(values).update(60, 5)
    assert row["mad"]["dispersion"] == 1 and row["mad"]["scale"] == 1.4826
    assert row["mad"]["deviation"] == pytest.approx(2.5 / 1.4826)
    near = series([10] * 4).update(60, 10.125)
    assert near["mad"]["deviation"] == near["zscore"]["deviation"] == 0
    exact = series([10] * 4).update(60, 10.25)
    assert exact["mad"]["deviation"] == exact["zscore"]["deviation"] == 0.25
    for direction in ("down", "both"):
        test = series([10] * 4, metric=replace(METRIC, direction=direction)).update(60, 6.5)
        assert test["mad"]["score"] == test["zscore"]["score"] == 0.7


def test_zero_scales_use_metric_floor_and_normalized_boundary_is_strict():
    for value, expected_admission in ((3.5, None), (math.nextafter(3.5, math.inf), "STATISTICAL_ANOMALY")):
        row = series([0] * 4).update(60, value)
        for method in ("mad", "zscore"):
            assert row[method]["scale"] == 1 and row[method]["dispersion"] == 0
            assert row[method]["deviation"] == value
            if value == 3.5:
                assert row[method]["score"] == 0.7
            else:
                assert row[method]["score"] > 0.7
        assert row["admission_reason"] == expected_admission


def test_duplicate_out_of_order_and_invalid_samples_never_fill_slots():
    engine = BaselineSeries(METRIC, SHORT)
    engine.update(0, 5)
    for t, value, expected in [(0, 90, "DUPLICATE_EVALUATION"), (-1, 89, "OUT_OF_ORDER_EVALUATION"),
                               (1, 80, "DUPLICATE_SLOT"), (15, None, "MISSING_SAMPLE"),
                               (30, math.nan, "INVALID_VALUE")]:
        assert engine.update(t, value)["admission_reason"] == expected
    incomplete = engine.update(45, 8, reason="LOW_TRAFFIC")
    assert incomplete["mad"]["score"] is incomplete["zscore"]["score"] is None
    assert incomplete["reason"] == "LOW_TRAFFIC" and incomplete["history_points"] == 1
    assert incomplete["history_last"] == 0 and incomplete["coverage"] == 0.25


def test_coverage_counts_occupied_slots_even_if_count_and_span_pass():
    policy = replace(SHORT, min_points=3)
    # B(63) ends at 48. Points 29 and 31 share the bin (18,33].
    engine = BaselineSeries(METRIC, policy)
    for t in (1, 29, 31, 48):
        # Mark an intermediate query as missing to avoid a >20 s query gap.
        if t == 29:
            engine.update(15, None)
        engine.update(t, 5)
    row = engine.update(63, 5)
    assert row["history_points"] == 4 and row["span_seconds"] == 47
    assert row["coverage"] == 0.75 and row["baseline_state"] == "WARMING"


def test_explicit_issue_clears_unreviewed_candidates_before_maturation():
    engine = series([10] * 5)
    snapshot = engine.snapshot.copy()
    impaired = engine.update(75, 12, guard="HTTP_5XX_HIGH")
    assert impaired["baseline_state"] == "FROZEN" and impaired["admission_reason"] == "HTTP_5XX_HIGH"
    assert impaired["mad"]["score"] > 0 and impaired["zscore"]["score"] > 0
    assert not engine.pending and engine.snapshot == snapshot
    missing = engine.update(90, None, reason="TARGET_DOWN", guard="TARGET_SCRAPE_FAILED")
    assert missing["reason"] == "TARGET_DOWN" and missing["admission_reason"] == "TARGET_SCRAPE_FAILED"
    assert missing["mad"]["score"] is missing["zscore"]["score"] is None


def test_long_statistical_fault_stays_frozen_then_stale_until_real_stable_recovery():
    engine = series([10] * 5)
    first = engine.update(75, 99)
    assert first["baseline_state"] == "FROZEN" and first["history_last"] == 60
    reference = engine.snapshot.copy()
    # The last mature point at first statistical detection was 60.
    for t in range(90, 3001, 15):
        row = engine.update(t, 99)
        assert row["baseline_state"] == ("FROZEN" if t <= 150 else "STALE")
        assert row["admission_reason"] == "STATISTICAL_ANOMALY"
        assert row["mad"]["score"] == (1 if t <= 150 else None)
        assert row["zscore"]["center"] == row["mad"]["center"] == 10
        assert engine.snapshot == reference and not engine.pending
    assert not engine.history and row["reason"] == "BASELINE_STALE"
    for t in (3015, 3030, 3045):
        row = engine.update(t, 10)
        assert row["baseline_state"] == "STALE" and row["mad"]["score"] is None
    assert engine.update(3060, 10)["baseline_state"] == "STALE"
    ready = engine.update(3075, 10)
    assert ready["baseline_state"] == "READY" and ready["history_first"] == 3015
    assert ready["mad"]["score"] == ready["zscore"]["score"] == 0


def test_default_http_recovery_waits_for_tail_and_five_continuous_good_minutes():
    engine = series([10] * 121, DEFAULT, replace(METRIC, tail_seconds=120))
    assert engine.update(1815, 20)["baseline_state"] == "FROZEN"
    for t in range(1830, 1935, 15):
        assert engine.update(t, 10)["admission_reason"] == "AGGREGATION_TAIL"
    for t in range(1935, 2235, 15):
        row = engine.update(t, 10)
        assert row["baseline_state"] == "RECOVERING" and row["stable_since"] == 1935
        assert row["history_last"] < 1815  # no recovery candidate has been promoted yet
    row = engine.update(2235, 10)
    # Sparse mixed history may still need more good points to meet all gates.
    assert any(at == 1935 for at, _ in engine.history)
    assert all(at <= 1815 or at >= 1935 for at, _ in engine.history)
    for t in range(2250, 2851, 15):
        row = engine.update(t, 10)
    assert row["baseline_state"] == "READY"


def test_default_expiry_uses_newest_accepted_point_rather_than_freeze_or_last_query():
    engine = series([10] * 121, DEFAULT)
    for t in range(1815, 3436, 15):
        row = engine.update(t, 99, guard="HTTP_P95_HIGH")
        assert row["history_last"] == 1620 and row["frozen_at"] == 1815
        if t <= 3420:
            assert row["baseline_state"] == "FROZEN" and row["mad"]["score"] == 1
        else:
            assert row["baseline_state"] == "STALE" and row["reason"] == "BASELINE_STALE"
            assert row["mad"]["score"] is row["zscore"]["score"] is None


def test_interrupted_recovery_resets_contiguous_wait_and_discards_its_pending_segment():
    engine = series([10] * 5)
    engine.update(75, 99)
    for t in (90, 105):
        engine.update(t, 10)
    assert len(engine.pending) == 2
    row = engine.update(120, None, reason="LOW_TRAFFIC")
    assert not engine.pending and row["baseline_state"] == "FROZEN" and row["stable_since"] is None
    assert engine.update(135, 10)["stable_since"] == 135


def test_forward_query_gap_does_not_promote_unchecked_candidates():
    engine = series([10] * 5)
    stale = engine.update(300, 10)
    assert stale["reason"] == "BASELINE_STALE" and stale["admission_reason"] == "OBSERVATION_GAP"
    assert not engine.pending and not engine.history


def test_guard_reminders_and_later_low_traffic_do_not_restart_the_feature_tail():
    engine = series([10] * 121, DEFAULT, replace(METRIC, tail_seconds=120))
    failed_at = 1810
    for t in range(1815, 1930, 15):
        row = engine.update(t, None, reason="TARGET_DOWN", guard="SCRAPE_FAILURE_IN_WINDOW", guard_at=failed_at)
        assert row["last_fault_at"] == failed_at and row["frozen_at"] == 1815
    for t in range(1935, 2025, 15):
        row = engine.update(t, None, reason="LOW_TRAFFIC")
        assert row["last_fault_at"] == failed_at and row["stable_since"] is None
    clear = engine.update(2025, 10)
    assert clear["stable_since"] == 2025 and clear["admission_reason"] == "RECOVERY_CANDIDATE"


def test_insufficient_history_without_fault_needs_stability_but_no_http_tail():
    engine = series([10] * 6, replace(SHORT, gap_seconds=30), replace(METRIC, tail_seconds=30))
    assert engine.snapshot is not None
    for t in (90, 105, 120, 135):
        engine.update(t, None, reason="LOW_TRAFFIC")
    clear = engine.update(150, 10)
    assert clear["last_fault_at"] is None and clear["stable_since"] == 150


def test_cached_reads_do_not_clear_short_streak_or_extend_it_over_a_coverage_gap():
    engine = series([10] * 5)
    engine.update(75, 11, guard="OBSERVED_HTTP_ERRORS")
    engine.update(90, 10)
    before = list(engine.pending)
    ignored = engine.update(95, None, reason="DUPLICATE_SOURCE")
    assert ignored["stable_since"] == 90 and ignored["mad"]["score"] is None
    assert list(engine.pending) == before
    assert engine.update(105, 10)["stable_since"] == 90
    engine.update(120, None, reason="DUPLICATE_SAMPLE")
    interrupted = engine.update(135, 10)
    assert interrupted["admission_reason"] == "OBSERVATION_GAP" and interrupted["stable_since"] is None
    assert not engine.pending


def test_deviation_overflow_saturates_with_json_safe_explanation_and_bad_reference_is_rejected():
    engine = series([0.01] * 5, metric=MetricPolicy(0.001, 0.002))
    result = engine.update(75, 1e308, guard="HTTP_P95_HIGH")
    for method in ("mad", "zscore"):
        assert result[method]["deviation_reason"] == "DEVIATION_OVERFLOW"
        assert result[method]["deviation"] is None and result[method]["score"] == 1
    json.dumps(result, allow_nan=False)
    # The even-sample median overflows in float arithmetic. It cannot replace a trusted reference.
    untrusted = series([1e308] * 4).update(60, 1e308)
    assert untrusted["reason"] == untrusted["reference_issue"] == "NONFINITE_BASELINE"
    assert untrusted["mad"]["center"] is untrusted["zscore"]["score"] is None
    json.dumps(untrusted, allow_nan=False)


@pytest.mark.parametrize("floor,effect", [(0, 0.1), (math.inf, 0.1), (0.1, math.nan), (0.1, -1)])
def test_unusable_metric_scales_are_rejected(floor, effect):
    with pytest.raises(ValueError):
        MetricPolicy(floor, effect)
