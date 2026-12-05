"""Paired Median/MAD and Z-Score baselines for one service, metric and feature version."""
from collections import deque
from dataclasses import dataclass
import math
from statistics import mean, median, stdev


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class BaselinePolicy:
    window_seconds: int = 1800
    gap_seconds: int = 180
    cadence_seconds: int = 15
    min_points: int = 96
    min_coverage: float = 0.8
    min_span_seconds: int = 1440
    expiry_seconds: int = 1800
    recovery_seconds: int = 300
    candidate_ttl_seconds: int = 600

    def __post_init__(self):
        times = (self.window_seconds, self.gap_seconds, self.cadence_seconds, self.expiry_seconds,
                 self.recovery_seconds, self.candidate_ttl_seconds)
        if any(type(n) is not int or n <= 0 for n in times):
            raise ValueError("Time policies must be positive integer seconds")
        if (self.window_seconds % self.cadence_seconds or type(self.min_points) is not int
                or not 2 <= self.min_points <= self.slots):
            raise ValueError("Expected whole history slots and a feasible sample count")
        if (not _finite(self.min_coverage) or not 0 < self.min_coverage <= 1
                or type(self.min_span_seconds) is not int or not 0 < self.min_span_seconds < self.window_seconds):
            raise ValueError("Invalid minimum coverage or span")
        if self.candidate_ttl_seconds < max(self.gap_seconds, self.recovery_seconds):
            raise ValueError("Candidate retention must cover quarantine and recovery")

    @property
    def slots(self):
        return self.window_seconds // self.cadence_seconds


@dataclass(frozen=True)
class MetricPolicy:
    scale_floor: float
    min_effect: float
    direction: str = "up"
    tail_seconds: int = 0

    def __post_init__(self):
        if not _finite(self.scale_floor) or self.scale_floor <= 0:
            raise ValueError("A finite positive scale floor is required")
        if not _finite(self.min_effect) or self.min_effect < 0:
            raise ValueError("A finite nonnegative minimum effect is required")
        if self.direction not in ("up", "down", "both") or type(self.tail_seconds) is not int or self.tail_seconds < 0:
            raise ValueError("Invalid metric direction or support duration")


def _normalize(r):
    if r <= 3.5:
        return 0.7 * (r / 3.5)
    if r >= 6:
        return 1.0
    return max(math.nextafter(0.7, 1.0), 0.7 + 0.3 * ((r - 3.5) / 2.5))


def _method(center, dispersion, scale, value, metric):
    deviation = score = deviation_reason = None
    if value is not None and center is not None:
        change = value - center
        if metric.direction == "both":
            delta = abs(change)
        elif metric.direction == "down":
            delta = max(0, -change)
        else:
            delta = max(0, change)
        if delta < metric.min_effect:
            deviation = 0.0
        elif math.isinf(delta):
            # Opposite-sign observations can overflow during subtraction,
            # even when their difference divided by the scale is representable.
            deviation = abs(value / scale - center / scale)
        else:
            deviation = delta / scale
        score = _normalize(deviation)
        if not math.isfinite(deviation):
            deviation, deviation_reason = None, "DEVIATION_OVERFLOW"
    return {"center": center, "dispersion": dispersion, "scale": scale,
            "deviation": deviation, "deviation_reason": deviation_reason, "score": score}


def _scores(snapshot, value, metric):
    results = {}
    for method in ("mad", "zscore"):
        stats = (None, None, None) if snapshot is None else snapshot[method]
        results[method] = _method(*stats, value, metric)
    return results


class BaselineSeries:
    """One bounded, ordered series. The caller supplies evidence known at observation time."""

    def __init__(self, metric_policy, policy=BaselinePolicy()):
        if metric_policy.tail_seconds > policy.gap_seconds:
            raise ValueError("Isolation must cover the metric's entire support interval")
        self.metric = metric_policy
        self.policy = policy
        self.history = deque(maxlen=policy.slots + 1)
        self.pending = deque(maxlen=math.ceil(policy.candidate_ttl_seconds / policy.cadence_seconds) + 1)
        self.snapshot = None
        self.reference_issue = None
        self.last_t = None
        self.last_noncached_t = None
        self.frozen_at = None
        self.last_fault_at = None
        self.stable_since = None

    def _prune(self, t):
        # The historical lower boundary is open, the maturity boundary closed.
        left = t - self.policy.gap_seconds - self.policy.window_seconds
        while self.history and self.history[0][0] <= left:
            self.history.popleft()
        while self.pending and (self.pending[0][0] <= left or
                                self.pending[0][0] < t - self.policy.candidate_ttl_seconds):
            self.pending.popleft()

    def _geometry(self, t):
        first = self.history[0][0] if self.history else None
        last = self.history[-1][0] if self.history else None
        right = t - self.policy.gap_seconds
        slots = {math.floor((right - at) / self.policy.cadence_seconds) for at, _ in self.history}
        return {"history_first": first, "history_last": last, "history_points": len(self.history),
                "span_seconds": last - first if first is not None else 0,
                "coverage": len(slots) / self.policy.slots}

    def _refresh(self, t):
        self.reference_issue = None
        while self.pending and self.pending[0][0] <= t - self.policy.gap_seconds:
            self.history.append(self.pending.popleft())
        geometry = self._geometry(t)
        if (geometry["history_points"] < self.policy.min_points or geometry["coverage"] < self.policy.min_coverage
                or geometry["span_seconds"] < self.policy.min_span_seconds):
            return False
        values = [value for _, value in self.history]
        center = median(values)
        mad = median(abs(value - center) for value in values)
        try:
            sigma = stdev(values)  # Sample standard deviation, ddof=1.
        except OverflowError:
            sigma = math.inf
        floor = self.metric.scale_floor
        robust = (center, mad, max(1.4826 * mad, floor))
        z_reference = (mean(values), sigma, max(sigma, floor))
        if not all(math.isfinite(n) for n in (*robust, *z_reference)):
            self.reference_issue = "NONFINITE_BASELINE"
            return False
        self.snapshot = {**geometry, "baseline_at": t, "mad": robust, "zscore": z_reference}
        return True

    def _hold(self, t, cause_at=None):
        if self.frozen_at is None:
            self.frozen_at = t
        if cause_at is not None and (self.last_fault_at is None or cause_at > self.last_fault_at):
            self.last_fault_at = cause_at
        self.stable_since = None
        self.pending.clear()

    def _queue(self, t, value):
        # One candidate per UTC cadence slot prevents bursts weighting the reference.
        step = self.policy.cadence_seconds
        if self.pending and math.floor(self.pending[-1][0] / step) == math.floor(t / step):
            return "DUPLICATE_SLOT"
        self.pending.append((t, value))
        return None

    def _state(self, t):
        if self.snapshot is None:
            return "WARMING"
        if t - self.snapshot["history_last"] > self.policy.expiry_seconds:
            return "STALE"
        if self.frozen_at is None:
            return "READY"
        return "RECOVERING" if self.stable_since is not None else "FROZEN"

    def _result(self, t, value, reason, admission_reason):
        state = self._state(t)
        if not reason and state == "WARMING" and self.reference_issue:
            reason = self.reference_issue
        if not reason and state in ("WARMING", "STALE"):
            reason = "BASELINE_" + state
        geometry = self.snapshot if self.snapshot is not None else self._geometry(t)
        return {**{k: geometry[k] for k in ("history_first", "history_last", "history_points", "coverage",
                                            "span_seconds")},
                "baseline_at": geometry.get("baseline_at"), "baseline_state": state,
                "reason": reason, "admission_reason": admission_reason, "reference_issue": self.reference_issue,
                "scale_floor": self.metric.scale_floor, "min_effect": self.metric.min_effect,
                "direction": self.metric.direction, "frozen_at": self.frozen_at,
                "last_fault_at": self.last_fault_at, "stable_since": self.stable_since,
                **_scores(self.snapshot, None if reason else value, self.metric)}

    def update(self, t, value, *, reason=None, guard=None, guard_at=None):
        """Score the observed value, then enqueue it if eligible. Times are UTC Unix seconds.

        reason means the metric is unusable; guard is independent evidence against
        learning (a valid metric may still be scored). guard_at dates the observed
        cause when a rolling window still contains an earlier fault.
        """
        if not _finite(t):
            raise ValueError("Expected a finite observation time")
        if guard_at is not None and (not guard or not _finite(guard_at) or guard_at > t):
            raise ValueError("A guard timestamp must belong to an observed guard and be no later than t")
        if self.last_t is not None and t <= self.last_t:
            problem = "DUPLICATE_EVALUATION" if t == self.last_t else "OUT_OF_ORDER_EVALUATION"
            return self._result(self.last_t, None, problem, problem)
        if self.last_noncached_t is not None and t - self.last_noncached_t > self.policy.cadence_seconds + 5:
            guard = guard or "OBSERVATION_GAP"
            guard_at = t
        self.last_t = t
        self._prune(t)
        if not guard and reason in ("DUPLICATE_SAMPLE", "DUPLICATE_SOURCE", "OUT_OF_ORDER_SAMPLE"):
            return self._result(t, None, reason, reason)
        self.last_noncached_t = t
        if not _finite(value):
            reason = reason or ("MISSING_SAMPLE" if value is None else "INVALID_VALUE")
        if reason:
            value = None
        if guard:
            self._hold(t, t if guard_at is None else guard_at)
            return self._result(t, value, reason, guard)
        if self.frozen_at is None and not self._refresh(t) and self.snapshot is not None:
            self._hold(t)

        if value is None:
            if self.frozen_at is not None:
                self._hold(t)  # A stable recovery requires continuous valid observations.
            return self._result(t, None, reason, reason)

        # Even after expiry, check compatibility with the last trusted reference
        # before admitting a recovery segment. Expired scores never leave _result.
        comparison = _scores(self.snapshot, value, self.metric)
        peak = max((m["score"] for m in comparison.values() if m["score"] is not None), default=0)
        if peak > 0.7:
            self._hold(t, t)
            return self._result(t, value, None, "STATISTICAL_ANOMALY")
        if self.frozen_at is not None:
            if peak >= 0.4:
                self._hold(t)
                return self._result(t, value, None, "OUTSIDE_RECOVERY_BAND")
            if self.last_fault_at is not None and t - self.last_fault_at < self.metric.tail_seconds:
                return self._result(t, value, None, "AGGREGATION_TAIL")
            if self.stable_since is None:
                self.stable_since = t
            if t - self.stable_since >= self.policy.recovery_seconds and self._refresh(t):
                self.frozen_at = self.last_fault_at = self.stable_since = None
                # A rebuilt reference can have a different center and scale.
                if any(m["score"] > 0.7 for m in _scores(self.snapshot, value, self.metric).values()):
                    self._hold(t, t)
                    return self._result(t, value, None, "STATISTICAL_ANOMALY")
        result = self._result(t, value, None, "RECOVERY_CANDIDATE" if self.frozen_at is not None else None)
        duplicate = self._queue(t, value)
        if duplicate:
            result["admission_reason"] = duplicate
        return result
