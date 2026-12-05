"""Construct Product IF splits from pinned capture evidence and an explicit time plan."""
from bisect import bisect_left
from collections import Counter
from collections.abc import Mapping
import gzip
import hashlib
import json
import math
from pathlib import Path

from availability_rule import AvailabilityState, evaluate_availability
from feature_batch import EVIDENCE, MATURITY, SAMPLES, validate_labels, window_labels
from feature_capture import CADENCE, WINDOW, unix, utc
from feature_source import RECORD_LOOKBACK_SECONDS
from feature_window import CORE_FIELDS, MAX_AGE, build_feature_window
from metrics_snapshot import SERVICES
from window_rules import RULES, evaluate_window


PRODUCT = "product-service"
ROLES = ("fit", "calibration", "release_validation", "test")


def _sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_plan(plan, samples_root):
    if plan["schemaVersion"] != 1:
        raise ValueError("Unsupported Product split plan version")
    batches = []
    seen = set()
    roles = set()
    run_intervals = []
    for item in plan["batches"]:
        run = item["runId"]
        if not isinstance(run, str) or not run or Path(run).name != run or run in (".", "..") or run in seen:
            raise ValueError("Expected unique batch directory names")
        seen.add(run)
        directory = Path(samples_root[run]) if isinstance(samples_root, Mapping) else Path(samples_root) / run
        path = directory / "manifest.json"
        # Git checkouts can convert the manifest to CRLF. Pin its UTF-8 text
        # with LF newlines; gzip archives below are pinned byte for byte.
        manifest_text = path.read_text(encoding="utf-8")
        if hashlib.sha256(manifest_text.encode("utf-8")).hexdigest() != item["manifestSha256"]:
            raise ValueError(f"Manifest checksum mismatch for {run}")
        manifest = json.loads(manifest_text)
        validate_labels(manifest)
        if (manifest["runId"], manifest["schemaVersion"], manifest["cadenceSeconds"],
                manifest["windowSeconds"], manifest["maturitySeconds"]) != (run, 1, CADENCE, WINDOW, MATURITY):
            raise ValueError(f"Unsupported capture format or wrong run ID: {run}")
        for name in (EVIDENCE, SAMPLES):
            if _sha256(directory / name) != manifest["sha256"][name]:
                raise ValueError(f"Archive checksum mismatch for {run}/{name}")
        segments = item["segments"]
        start, end = unix(manifest["startUtc"]), unix(manifest["endUtc"])
        if any(start < other_end and end > other_start for other_start, other_end in run_intervals):
            raise ValueError("Overlapping batch times could reuse the same Product observations")
        run_intervals.append((start, end))
        previous = start
        for segment in segments:
            role = segment["role"]
            if role not in (*ROLES, "excluded") or (role == "excluded" and not segment.get("reason")):
                raise ValueError("Expected a split role or an explicit exclusion reason")
            left, right = unix(segment["startUtc"]), unix(segment["endUtc"])
            if left != previous or right <= left or right > end:
                raise ValueError("Split segments must be contiguous and ordered within the batch")
            roles.add(role)
            previous = right
        if previous != end:
            raise ValueError("Split segments must cover the entire batch")
        if manifest["faults"] and len(segments) != 1:
            raise ValueError("A fault experiment must be assigned as one whole batch")
        exclusions = item.get("exclusions", [])
        for interval in exclusions:
            if not interval["reason"] or not start <= unix(interval["startUtc"]) < unix(interval["endUtc"]) <= end:
                raise ValueError("Expected a reason and a bounded exclusion interval")
        batches.append((directory, manifest, item))
    if set(ROLES) - roles:
        raise ValueError("The plan must assign all four Product IF roles")
    return batches


def _quality_mask(row, query, states):
    """Replay the archived quality record on the continuous batch clock. Only vetoes leave this function."""
    reasons = list(row["admission_reasons"])
    fields = dict(row["features"])
    for name in (*CORE_FIELDS, "request_count_estimate"):
        field = fields[name]
        reasons.extend(field["missing_reasons"])
        # This is the oldest of the last required underlying scrape timestamps
        # for this field, as recorded by build_feature_window, not the rule clock t.
        if field["value"] is not None and not 0 <= query - field["source_time"] <= MAX_AGE:
            reason = f"STALE_QUERY_SOURCE_{name.upper()}"
            reasons.append(reason)
            fields[name] = {**field, "is_missing": True, "value": None, "missing_reason": reason}
    observed = {**row, "features": fields}
    for rule in RULES:
        decision = evaluate_window(rule, states[rule.code], observed)
        states[rule.code] = decision.state
        if decision.quality_reason:
            reasons.append(f"{rule.code}_{decision.quality_reason}")
        if decision.state.phase != "NORMAL":
            reasons.append(f"{rule.code}_{decision.state.phase}")
    return reasons


def _partition(directory, manifest, segments, service=PRODUCT):
    """Assign raw evidence to fixed roles; continuous rule/quality history can only exclude rows."""
    ends = [unix(segment["endUtc"]) for segment in segments]
    first = unix(segments[0]["startUtc"])
    parts = [[] for _ in segments]
    counts = Counter(rounds=0, repeatedOrOldEvaluations=0, platformFaults=0)
    previous_query = last_t = interruption = None
    states = {rule.code: AvailabilityState() for rule in RULES}
    with (gzip.open(directory / EVIDENCE, "rt", encoding="utf-8") as stream,
          gzip.open(directory / SAMPLES, "rt", encoding="utf-8") as archive):
        samples = (r for r in map(json.loads, archive) if r["service.name"] == service)
        for frame in map(json.loads, stream):
            query = unix(frame["queryUtc"])
            if (frame["runId"] != manifest["runId"] or not first <= query <= ends[-1]
                    or (previous_query is not None and query <= previous_query)):
                raise ValueError("Capture queries must be ordered and inside the assigned run")
            counts["rounds"] += 1
            if previous_query is not None and query - previous_query > CADENCE + 0.001:
                interruption = query
            previous_query = query
            if "platformFault" in frame:
                counts["platformFaults"] += 1
                interruption = query
                for rule in RULES:
                    states[rule.code] = evaluate_availability(
                        states[rule.code], evaluated_at=query, up=None, sample_at=None,
                        config=rule.config, quality_reason="COLLECTOR_QUERY_FAILED").state
                continue
            t = frame["t"]
            if (type(t) not in (int, float) or not math.isfinite(t) or not first <= t <= ends[-1]
                    or not 0 <= query - t <= RECORD_LOOKBACK_SECONDS
                    or set(frame["records"]) != set(SERVICES) or set(frame["logs"]) != set(SERVICES)):
                raise ValueError("Invalid capture recording time or service inventory")
            if last_t is not None and t <= last_t:
                counts["repeatedOrOldEvaluations"] += 1
                continue
            if last_t is not None and t - last_t > CADENCE + 0.001:
                interruption = max(t, interruption) if interruption is not None else t
            last_t = t
            # Individual supports are (t-120,t]. The point at a shared right
            # endpoint belongs to the ending segment, irrespective of query lag.
            part = parts[bisect_left(ends, t)]
            sample = next(samples, None)
            if (sample is None or sample["queryUtc"] != frame["queryUtc"] or sample["evaluation_time"] != t
                    or sample["runId"] != manifest["runId"] or unix(sample["window_start"]) != t - WINDOW
                    or unix(sample["window_end"]) != t or sample["feature_version"] != "if_core4_v1"):
                raise ValueError("Product quality sample and raw evidence are not aligned")
            mask = _quality_mask(sample, query, states)
            if interruption is not None and interruption > t - WINDOW:
                mask.append("COLLECTION_GAP_IN_SUPPORT")
            part.append((t, frame["queryUtc"], frame["records"][service], frame["logs"][service], mask))
        if next(samples, None) is not None:
            raise ValueError("Unexpected Product quality sample without raw evidence")
    return parts, dict(counts)


def _segment_rows(manifest, segment, exclusions, rounds, update_as_of=None, service=PRODUCT):
    start = unix(segment["startUtc"])
    daily_role = update_as_of is not None and segment["role"] in ("fit", "calibration", "release_validation")
    reviewed = unix(manifest["reviewedUtc"])
    for t, query, source, logs, mask in rounds:
        left = t - WINDOW
        annotation = window_labels(manifest, t, service)
        reasons = [*mask, *annotation["exclusions"]]
        for interval in exclusions:
            if unix(interval["startUtc"]) <= t and unix(interval["endUtc"]) > left:
                reasons.append(interval["reason"])
        if left < start:
            reasons.append("CROSS_BOUNDARY_SUPPORT")
        if segment["role"] == "excluded":
            reasons.append(segment["reason"])
        if daily_role:
            if left < update_as_of - 24 * 60 * 60:
                reasons.append("UPDATE_SUPPORT_BEFORE_24H")
            if t > update_as_of - MATURITY:
                reasons.append("UPDATE_LABEL_NOT_MATURE")
            if reviewed > update_as_of:
                reasons.append("UPDATE_REVIEW_AFTER_AS_OF")
        vector = None
        if left >= start and segment["role"] != "excluded":
            row = build_feature_window(service, t, source, log_window=logs, fill="none",
                                       normal_confirmed=not annotation["exclusions"])
            reasons.extend(row["admission_reasons"])
            for field in CORE_FIELDS:
                reasons.extend(row["features"][field]["missing_reasons"])
            if not reasons:
                vector = [row["features"][field]["value"] for field in CORE_FIELDS]
        record = {"runId": manifest["runId"], "queryUtc": query, "startUtc": utc(left),
                  "endUtc": utc(t), "load": annotation["load"]}
        yield t, record, vector, list(dict.fromkeys(reasons))


def prepare_splits(plan_path, samples_root, *, service=PRODUCT, allow_empty_test=False):
    """Read a samples root or run-to-directory mapping. Return selected records by role and the audit."""
    if service not in SERVICES:
        raise ValueError("Expected one of the six business services")
    plan = json.loads(Path(plan_path).read_bytes())
    update_as_of = None
    if "updateAsOfUtc" in plan:
        if not isinstance(plan["updateAsOfUtc"], str):
            raise ValueError("updateAsOfUtc requires a timestamp with a UTC offset")
        update_as_of = unix(plan["updateAsOfUtc"])
    batches = _read_plan(plan, samples_root)
    selected = {role: [] for role in ROLES}
    stats = {role: {"windows": 0, "eligible": 0, "selected": 0, "nonOverlappingBlocks": 0,
                    "eligibleByLoad": Counter(), "byLoad": Counter(), "nonOverlappingBlocksByLoad": Counter(),
                    "exclusions": Counter()}
             for role in (*ROLES, "excluded")}
    audit = {"roles": stats, "batches": {}, "windows": []}
    if update_as_of is not None:
        audit["updateAsOfUtc"] = utc(update_as_of)
    for directory, manifest, item in batches:
        partitions, capture = _partition(directory, manifest, item["segments"], service)
        audit["batches"][item["runId"]] = {**capture, "manifestSha256": item["manifestSha256"],
                                           "sha256": manifest["sha256"]}
        for segment, rounds in zip(item["segments"], partitions, strict=True):
            role = segment["role"]
            last_block_end = None
            counts = stats[role]
            for t, record, vector, reasons in _segment_rows(manifest, segment, item.get("exclusions", []),
                                                            rounds, update_as_of, service):
                counts["windows"] += 1
                if vector is not None:
                    counts["eligible"] += 1
                    counts["eligibleByLoad"][record["load"]] += 1
                    if last_block_end is None or t - WINDOW >= last_block_end:
                        last_block_end = t
                        counts["nonOverlappingBlocks"] += 1
                        counts["nonOverlappingBlocksByLoad"][record["load"]] += 1
                    elif role == "fit":
                        reasons.append("FIT_STRIDE")
                if not reasons:
                    record["vector"] = vector
                    selected[role].append(record)
                    counts["selected"] += 1
                    counts["byLoad"][record["load"]] += 1
                counts["exclusions"].update(reasons)
                audit["windows"].append({**record, "role": role, "selected": not reasons, "reasons": reasons})
    for role in ROLES:
        # Daily candidates can be rejected for zero eligible blocks. Return
        # those counts and their exclusions so the caller can report the gap.
        if not selected[role] and (update_as_of is None or (role == "test" and not allow_empty_test)):
            raise ValueError(f"No eligible Product windows for {role}")
    return selected, audit
