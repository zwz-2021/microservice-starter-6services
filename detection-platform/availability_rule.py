"""Timed rule state machine and the raw Prometheus scrape availability rule."""
from dataclasses import dataclass, fields, replace
from fractions import Fraction
import math


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _seconds_past_limit(start, end, limit):
    # Prometheus timestamps and CLI durations denote decimal seconds. Binary
    # subtraction of Unix timestamps can shift an exact millisecond boundary.
    return Fraction(str(end)) - Fraction(str(start)) - Fraction(str(limit))


@dataclass(frozen=True)
class AvailabilityConfig:
    trigger_seconds: float = 30
    recovery_seconds: float = 30
    max_age_seconds: float = 45
    max_gap_seconds: float = 20

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if not _finite_number(value) or value < 0:
                raise ValueError(f"{field.name} must be a finite nonnegative number")
        if self.max_gap_seconds == 0:
            raise ValueError("max_gap_seconds must be positive")


@dataclass(frozen=True)
class AvailabilityState:
    phase: str = "NORMAL"
    since: float | None = None  # First qualifying scrape of a pending trigger or recovery.
    last_sample_at: float | None = None
    last_evaluated_at: float | None = None
    last_fresh_evaluation: float | None = None
    interrupted_at: float | None = None  # Last unevaluable round that broke continuity.
    last_http_source_at: float | None = None
    last_request_source_at: float | None = None


@dataclass(frozen=True)
class AvailabilityDecision:
    state: AvailabilityState
    raw_score: float | None
    eligible_score: float | None
    quality_reason: str | None = None
    opened: bool = False
    recovered: bool = False


def should_enqueue(score):
    """Queue only a finite, normalized score strictly above the unrounded threshold."""
    return _finite_number(score) and 0.7 < score <= 1.0


def _break_streak(state):
    # Data loss cannot close an outstanding episode.
    phase = "FIRING" if state.phase in ("FIRING", "RECOVERING") else "NORMAL"
    return replace(state, phase=phase, since=None)


def evaluate_availability(state, *, evaluated_at, sample_at, up,
                          config=AvailabilityConfig(), quality_reason=None):
    """Evaluate TARGET_SCRAPE_FAILED using the original scrape clock."""
    if quality_reason is None:
        if up is None or sample_at is None:
            quality_reason = "MISSING_SAMPLE"
        elif not _finite_number(up) or up not in (0, 1):
            quality_reason = "INVALID_UP"
    return evaluate_condition(state, evaluated_at=evaluated_at, sample_at=sample_at,
                              trigger=up == 0, recovery=up == 1, raw_score=int(up == 0),
                              config=config, quality_reason=quality_reason)


def evaluate_condition(state, *, evaluated_at, sample_at, trigger, recovery, raw_score,
                       config, quality_reason=None):
    """Advance one service/rule with independent entry and recovery predicates.

    Both clocks use UTC Unix seconds. A quality failure breaks confirmation
    in either direction and holds any open event until recovery is observed.
    """
    if not _finite_number(evaluated_at):
        raise ValueError("evaluated_at must be finite Unix seconds")
    previous_evaluation = state.last_evaluated_at
    if previous_evaluation is not None and evaluated_at <= previous_evaluation:
        reason = "DUPLICATE_EVALUATION" if evaluated_at == previous_evaluation else "OUT_OF_ORDER_EVALUATION"
        return AvailabilityDecision(state, None, None, reason)

    state = replace(state, last_evaluated_at=evaluated_at)
    previous_sample = state.last_sample_at
    # Re-reading a cached sample is a query, but not a new observation. After
    # an explicit interruption there is no streak to carry over that boundary.
    previous_observation = state.last_fresh_evaluation if state.interrupted_at is None else previous_evaluation
    evaluation_gap = (previous_observation is not None
                      and _seconds_past_limit(previous_observation, evaluated_at, config.max_gap_seconds) > 0)
    ignored_reason = quality_reason if quality_reason == "SAMPLE_BEFORE_INTERRUPTION" else None
    # Phase 3.3 suppresses a cached gauge's value. Its timestamp still lets
    # us ignore the repeat/older point under the same clock policy as raw up.
    # A new window marked DUPLICATE_SOURCE remains unevaluable.
    if quality_reason in (None, "DUPLICATE_SOURCE"):
        if sample_at is None:
            quality_reason = "MISSING_SAMPLE"
        elif not _finite_number(sample_at):
            quality_reason = "INVALID_SAMPLE_TIME"
        elif previous_sample is not None and sample_at < previous_sample:
            ignored_reason = "OUT_OF_ORDER_SAMPLE"
        elif sample_at > evaluated_at:
            quality_reason = "FUTURE_SAMPLE"
        elif _seconds_past_limit(sample_at, evaluated_at, config.max_age_seconds) > 0:
            quality_reason = "STALE_SAMPLE"
        elif sample_at == previous_sample:
            ignored_reason = "DUPLICATE_SAMPLE"
        elif state.interrupted_at is not None and sample_at <= state.interrupted_at:
            ignored_reason = "SAMPLE_BEFORE_INTERRUPTION"
    if ignored_reason:
        if not evaluation_gap:
            return AvailabilityDecision(state, None, None, ignored_reason)
        # Seeing a cached point after an evaluation outage cannot hide the
        # outage or let other cached points backfill it in subsequent rounds.
        quality_reason = "OBSERVATION_GAP"
    if quality_reason is not None:
        interrupted = replace(_break_streak(state), interrupted_at=evaluated_at)
        return AvailabilityDecision(interrupted, None, None, quality_reason)

    # A new scrape after a gap is the first point of a new streak. Neither a
    # source-clock gap nor a missed evaluation interval contributes duration.
    source_gap = (previous_sample is not None
                  and _seconds_past_limit(previous_sample, sample_at, config.max_gap_seconds) > 0)
    if evaluation_gap or source_gap:
        state = _break_streak(state)
        quality_reason = "OBSERVATION_GAP"
    state = replace(state, last_sample_at=sample_at, last_fresh_evaluation=evaluated_at, interrupted_at=None)

    if trigger:
        if state.phase in ("FIRING", "RECOVERING"):
            return AvailabilityDecision(replace(state, phase="FIRING", since=None), raw_score, raw_score,
                                        quality_reason)
        since = state.since if state.phase == "PENDING" else sample_at
        if _seconds_past_limit(since, sample_at, config.trigger_seconds) >= 0:
            return AvailabilityDecision(replace(state, phase="FIRING", since=None), raw_score, raw_score,
                                        quality_reason, opened=should_enqueue(raw_score))
        return AvailabilityDecision(replace(state, phase="PENDING", since=since), raw_score, 0, quality_reason)

    if state.phase in ("FIRING", "RECOVERING"):
        if not recovery:
            return AvailabilityDecision(replace(state, phase="FIRING", since=None), raw_score, 0, quality_reason)
        since = state.since if state.phase == "RECOVERING" else sample_at
        if _seconds_past_limit(since, sample_at, config.recovery_seconds) < 0:
            return AvailabilityDecision(replace(state, phase="RECOVERING", since=since), raw_score, 0, quality_reason)
        return AvailabilityDecision(replace(state, phase="NORMAL", since=None), raw_score, 0,
                                    quality_reason, recovered=True)
    return AvailabilityDecision(replace(state, phase="NORMAL", since=None), raw_score, 0, quality_reason)
