"""Replay one TARGET_SCRAPE_FAILED state with controlled evaluation and source clocks."""
from dataclasses import replace

import pytest

from availability_rule import (
    AvailabilityConfig, AvailabilityState, evaluate_availability, should_enqueue,
)


def observe(state, sample_at, up, *, at=None, **kwargs):
    return evaluate_availability(state, up=up, sample_at=sample_at,
                                 evaluated_at=sample_at if at is None else at, **kwargs)


def firing_state():
    state = AvailabilityState()
    for t in (0, 15, 30):
        state = observe(state, t, 0).state
    assert state.phase == "FIRING"
    return state


def test_full_lifecycle_opens_once_and_closes_after_continuous_recovery():
    timeline = [(0, 1), (15, 0), (30, 0), (45, 0), (60, 0), (75, 1), (90, 1),
                (105, 0), (120, 1), (135, 1), (150, 1), (165, 1), (180, 0),
                (195, 0), (210, 0)]
    state = AvailabilityState()
    phases, opened, recovered = [], [], []
    for t, up in timeline:
        result = observe(state, t, up)
        state = result.state
        phases.append(state.phase)
        if result.opened:
            opened.append(t)
        if result.recovered:
            recovered.append(t)
        assert result.quality_reason is None
        assert result.raw_score == 1 - up
        assert result.eligible_score == int(state.phase == "FIRING")
    assert phases == ["NORMAL", "PENDING", "PENDING", "FIRING", "FIRING", "RECOVERING",
                      "RECOVERING", "FIRING", "RECOVERING", "RECOVERING", "NORMAL", "NORMAL",
                      "PENDING", "PENDING", "FIRING"]
    assert opened == [45, 210]
    assert recovered == [150]


def test_configured_durations_use_source_seconds_and_include_exact_threshold():
    config = AvailabilityConfig(trigger_seconds=60, recovery_seconds=20)
    state = AvailabilityState()
    for sample_at in (0, 15, 30, 45, 59):
        result = observe(state, sample_at, 0, at=sample_at + 5, config=config)
        assert result.state.phase == "PENDING" and not result.opened
        state = result.state
    alarm = observe(state, 60, 0, at=65, config=config)
    assert alarm.opened
    first_good = observe(alarm.state, 75, 1, at=80, config=config)
    still_open = observe(first_good.state, 94, 1, at=99, config=config)
    assert still_open.state.phase == "RECOVERING" and not still_open.recovered
    assert observe(still_open.state, 95, 1, at=100, config=config).recovered


def test_zero_durations_open_and_recover_on_first_valid_sample():
    config = AvailabilityConfig(trigger_seconds=0, recovery_seconds=0)
    alarm = observe(AvailabilityState(), 0, 0, config=config)
    assert alarm.opened and alarm.eligible_score == 1
    recovery = observe(alarm.state, 15, 1, config=config)
    assert recovery.recovered and recovery.state.phase == "NORMAL"


def test_decimal_thresholds_on_prometheus_unix_millisecond_timestamps():
    config = AvailabilityConfig(trigger_seconds=0.1, recovery_seconds=0.1,
                                max_age_seconds=0.1, max_gap_seconds=0.1)
    pending = observe(AvailabilityState(), 1700000000.000, 0, config=config)
    just_before = observe(pending.state, 1700000000.099, 0, config=config)
    assert not just_before.opened
    opened = observe(just_before.state, 1700000000.100, 0, config=config)
    assert opened.opened
    # Both the evaluation gap and source gap are exactly 100 milliseconds.
    recovering = observe(opened.state, 1700000000.200, 1, config=config)
    assert recovering.quality_reason is None and recovering.state.phase == "RECOVERING"
    assert observe(recovering.state, 1700000000.300, 1, config=config).recovered
    beyond_gap = observe(opened.state, 1700000000.201, 1, config=config)
    assert beyond_gap.quality_reason == "OBSERVATION_GAP"

    exact_age = observe(AvailabilityState(), 1700000000.100, 1, at=1700000000.200, config=config)
    assert exact_age.quality_reason is None
    over_age = observe(AvailabilityState(), 1700000000.100, 1, at=1700000000.201, config=config)
    assert over_age.quality_reason == "STALE_SAMPLE"


def test_duplicate_and_out_of_order_observations_cannot_advance_or_rewrite_streaks():
    pending = observe(AvailabilityState(), 10, 0).state
    replay = observe(pending, 10, 1)
    assert replay.state == pending and replay.quality_reason == "DUPLICATE_EVALUATION"
    old_round = observe(pending, 9, 1)
    assert old_round.state == pending and old_round.quality_reason == "OUT_OF_ORDER_EVALUATION"
    later_query = observe(pending, 10, 1, at=20)
    assert later_query.quality_reason == "DUPLICATE_SAMPLE"
    assert later_query.state.since == 10 and later_query.raw_score is None
    old_sample = observe(later_query.state, 7, 1, at=21)
    assert old_sample.quality_reason == "OUT_OF_ORDER_SAMPLE"
    assert old_sample.state.phase == "PENDING" and old_sample.state.since == 10
    fresh = observe(old_sample.state, 25, 0, at=30)
    assert fresh.state.phase == "PENDING" and fresh.eligible_score == 0
    assert observe(fresh.state, 40, 0, at=45).opened

    recovering = observe(firing_state(), 45, 1).state
    repeated = observe(recovering, 45, 1, at=60)
    assert repeated.eligible_score is None and not repeated.recovered
    assert repeated.state.phase == "RECOVERING" and repeated.state.since == 45


@pytest.mark.parametrize("reason", [None, "TARGET_MISSING", "COLLECTOR_QUERY_FAILED"])
def test_missing_round_breaks_pending_and_holds_open_episode_for_fresh_recovery(reason):
    pending = observe(AvailabilityState(), 15, 0).state
    unknown = observe(pending, None, None, at=30, quality_reason=reason)
    assert unknown.state.phase == "NORMAL" and unknown.state.since is None
    assert unknown.raw_score is None and unknown.eligible_score is None
    assert unknown.quality_reason == (reason or "MISSING_SAMPLE")
    cached = observe(unknown.state, 28, 0, at=45)
    assert cached.state.phase == "NORMAL" and cached.quality_reason == "SAMPLE_BEFORE_INTERRUPTION"
    restart = observe(cached.state, 50, 0, at=55)
    assert restart.state.phase == "PENDING" and restart.state.since == 50

    recovering = observe(firing_state(), 45, 1).state
    interrupted = observe(recovering, None, None, at=60, quality_reason=reason)
    assert interrupted.state.phase == "FIRING" and interrupted.state.since is None
    assert not interrupted.opened and not interrupted.recovered
    state = observe(interrupted.state, 70, 1).state
    assert state.phase == "RECOVERING" and state.since == 70
    after_15 = observe(state, 85, 1)
    assert not after_15.recovered
    assert observe(after_15.state, 100, 1).recovered


@pytest.mark.parametrize(("up", "sample_at", "at", "reason"), [
    (0, 0, 46, "STALE_SAMPLE"),       # An old duplicate also breaks continuity.
    (1, 20, 15, "FUTURE_SAMPLE"),
    (2, 15, 15, "INVALID_UP"),
    (True, 15, 15, "INVALID_UP"),
    (float("nan"), 15, 15, "INVALID_UP"),
    (float("inf"), 15, 15, "INVALID_UP"),
    (0, float("nan"), 15, "INVALID_SAMPLE_TIME"),
])
def test_invalid_observations_cannot_become_target_failures(up, sample_at, at, reason):
    state = observe(AvailabilityState(), 0, 0).state
    result = observe(state, sample_at, up, at=at)
    assert result.state.phase == "NORMAL" and result.state.since is None
    assert result.raw_score is result.eligible_score is None
    assert result.quality_reason == reason
    assert not result.opened and not result.recovered


def test_sample_at_exact_age_limit_is_fresh_and_pending_clears_on_success():
    first = observe(AvailabilityState(), 0, 0, at=45)
    assert first.raw_score == 1 and first.state.phase == "PENDING"
    cleared = observe(first.state, 15, 1, at=60)
    assert cleared.state.phase == "NORMAL" and cleared.state.since is None
    assert not cleared.recovered


def test_missed_scrape_or_evaluation_restarts_duration_in_both_directions():
    first = observe(AvailabilityState(), 0, 0).state
    source_gap = observe(first, 30, 0)
    assert source_gap.quality_reason == "OBSERVATION_GAP" and not source_gap.opened
    assert source_gap.state.since == 30
    state = observe(source_gap.state, 45, 0).state
    assert observe(state, 60, 0).opened

    recovering = observe(firing_state(), 45, 1).state
    # Cached samples only 15 seconds apart, but no evaluation ran for 30 seconds.
    evaluation_gap = observe(recovering, 60, 1, at=75)
    assert evaluation_gap.quality_reason == "OBSERVATION_GAP" and not evaluation_gap.recovered
    assert evaluation_gap.state.since == 60 and evaluation_gap.state.phase == "RECOVERING"
    later = observe(evaluation_gap.state, 75, 1, at=90)
    assert not later.recovered
    assert observe(later.state, 90, 1, at=105).recovered


@pytest.mark.parametrize("cached_scrape", [0, -1])
def test_duplicate_or_out_of_order_scrape_cannot_hide_a_missed_evaluation(cached_scrape):
    pending = observe(AvailabilityState(), 0, 0).state
    after_outage = observe(pending, cached_scrape, 0, at=35)
    assert after_outage.quality_reason == "OBSERVATION_GAP"
    assert after_outage.state.phase == "NORMAL" and after_outage.state.since is None
    state = after_outage.state
    for later_query, older_scrape in [(40, 15), (45, 30)]:
        cached = observe(state, older_scrape, 0, at=later_query)
        assert cached.quality_reason == "SAMPLE_BEFORE_INTERRUPTION"
        assert not cached.opened and cached.eligible_score is None
        state = cached.state
    restart = observe(state, 45, 0, at=46)
    assert restart.state.phase == "PENDING" and restart.state.since == 45


def test_polling_the_same_cached_point_each_cycle_does_not_preserve_a_streak_indefinitely():
    first = observe(AvailabilityState(), 0, 0).state
    duplicate = observe(first, 0, 0, at=15)
    assert duplicate.state.phase == "PENDING" and duplicate.state.last_fresh_evaluation == 0
    gap = observe(duplicate.state, 0, 0, at=30)
    assert gap.state.phase == "NORMAL" and gap.quality_reason == "OBSERVATION_GAP"
    cached = observe(gap.state, 15, 0, at=40)
    later = observe(cached.state, 30, 0, at=45)
    assert not later.opened and later.state.phase == "NORMAL"
    fresh = observe(later.state, 45, 0, at=46)
    assert fresh.state.phase == "PENDING" and fresh.state.since == 45


def test_stale_duplicate_during_recovery_keeps_original_episode_open():
    recovering = observe(firing_state(), 45, 1).state
    stale = observe(recovering, 45, 1, at=91)
    assert stale.quality_reason == "STALE_SAMPLE"
    assert stale.state.phase == "FIRING" and stale.state.since is None
    assert not stale.recovered and stale.eligible_score is None


@pytest.mark.parametrize(("score", "eligible"), [
    (None, False), (0, False), (0.699999, False), (0.700000, False), (0.700001, True),
    (1, True), (True, False), (float("nan"), False), (float("inf"), False), (1.01, False),
])
def test_strict_candidate_score(score, eligible):
    assert should_enqueue(score) is eligible


@pytest.mark.parametrize(("name", "value"), [("trigger_seconds", -1), ("recovery_seconds", -1),
                                             ("max_age_seconds", float("nan")),
                                             ("max_gap_seconds", True), ("max_gap_seconds", 0)])
def test_rejects_unusable_configuration(name, value):
    with pytest.raises(ValueError, match=name):
        replace(AvailabilityConfig(), **{name: value})
