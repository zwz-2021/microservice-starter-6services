"""Package labeled feature windows and reproduce them offline from saved source evidence."""
import argparse
from collections import Counter, deque
from contextlib import contextmanager
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from availability_rule import AvailabilityState, evaluate_availability
from feature_capture import CADENCE, WINDOW, unix, utc
from feature_source import RECORD_LOOKBACK_SECONDS
from feature_window import MIN_REQUESTS, build_feature_window
from metrics_snapshot import SERVICES


EVIDENCE = "evidence.jsonl.gz"
SAMPLES = "samples.jsonl.gz"
MATURITY = 180


def validate_labels(labels):
    start, end = unix(labels["startUtc"]), unix(labels["endUtc"])
    if start >= end or not labels["runId"] or sorted(labels["services"]) != sorted(SERVICES):
        raise ValueError("Expected a bounded run and the six business services")
    if unix(labels["reviewedUtc"]) < end:
        raise ValueError("Label review must follow the run")
    previous = start
    for key in ("loads", "faults", "recoveries"):
        for item in labels[key]:
            left, right = unix(item["startUtc"]), unix(item["endUtc"])
            if not start <= left < right <= end:
                raise ValueError(f"{key} interval outside run")
            if key == "loads":
                if left < previous or not item["load"] or not 0 <= item["successes"] <= item["requests"]:
                    raise ValueError("Invalid or overlapping load intervals")
                previous = right
            elif not item["experimentId"] or not item["services"] or set(item["services"]) - set(SERVICES):
                raise ValueError("Invalid fault/recovery attribution")
    faults = {item["experimentId"]: item for item in labels["faults"]}
    recovered = set()
    if len(faults) != len(labels["faults"]):
        raise ValueError("Duplicate fault ID")
    for item in labels["recoveries"]:
        ident = item["experimentId"]
        fault = faults.get(ident)
        if (fault is None or ident in recovered or set(item["services"]) != set(fault["services"])
                or unix(item["startUtc"]) < unix(fault["endUtc"])):
            raise ValueError("Recovery label must follow its matching fault")
        recovered.add(ident)


def window_labels(labels, t, service):
    left = t - WINDOW
    def overlaps(segment):
        # Annotation intervals are [start,end); feature support is (left,t].
        return unix(segment["startUtc"]) <= t and unix(segment["endUtc"]) > left

    loads = [segment for segment in labels["loads"] if overlaps(segment)]
    reasons = []
    covered = left
    names = []
    for segment in loads:
        if unix(segment["startUtc"]) > covered:
            reasons.append("UNLABELLED_SUPPORT")
        covered = unix(segment["endUtc"])
        if not names or segment["load"] != names[-1]:
            names.append(segment["load"])
        if segment["requests"] <= 0 or segment["successes"] != segment["requests"]:
            reasons.append("BUSINESS_SUCCESS_UNCONFIRMED")
        if segment.get("requestsByService", {}).get(service, 0) <= 0:
            reasons.append("SERVICE_TRAFFIC_UNCONFIRMED")
    if covered <= t:
        reasons.append("UNLABELLED_SUPPORT")
    faults = [s for s in labels["faults"] if overlaps(s)]
    recoveries = [s for s in labels["recoveries"] if overlaps(s)]
    if faults:
        reasons.append("FAULT_IN_SUPPORT")
    if recoveries:
        reasons.append("RECOVERY_IN_SUPPORT")
    recovery_starts = {s["experimentId"]: unix(s["startUtc"]) for s in labels["recoveries"]}
    if any(unix(s["endUtc"]) <= t and recovery_starts.get(s["experimentId"], float("inf")) > left
           and unix(s["endUtc"]) < recovery_starts.get(s["experimentId"], float("inf"))
           for s in labels["faults"]):
        reasons.append("RECOVERY_UNCONFIRMED")
    if unix(labels["reviewedUtc"]) - t < MATURITY:
        reasons.append("LABEL_NOT_MATURE")
    group = "->".join(names) if names else "unlabelled"
    if "UNLABELLED_SUPPORT" in reasons:
        group = "partial" if loads else "unlabelled"
    return {"load": group, "faults": [s["experimentId"] for s in faults if service in s["services"]],
            "recoveries": [s["experimentId"] for s in recoveries if service in s["services"]],
            "exclusions": list(dict.fromkeys(reasons))}


def derive(frames, labels, fill, summary):
    validate_labels(labels)
    states = {service: AvailabilityState() for service in SERVICES}
    history = {service: deque(maxlen=WINDOW // CADENCE + 1) for service in SERVICES}
    last_t = previous_query = last_interruption = None
    for frame in frames:
        query = unix(frame["queryUtc"])
        if frame["runId"] != labels["runId"] or (previous_query is not None and query <= previous_query):
            raise ValueError("Evidence must contain one run in strictly ascending query order")
        if previous_query is not None and query - previous_query > CADENCE + 0.001:
            summary["queryGaps"] += 1
            last_interruption = query
        previous_query = query
        summary["rounds"] += 1
        if "platformFault" in frame:
            summary["platformFaults"] += 1
            last_interruption = query
            for service, state in states.items():
                states[service] = evaluate_availability(state, evaluated_at=query, up=None, sample_at=None,
                                                       quality_reason="COLLECTOR_QUERY_FAILED").state
            continue
        t = frame["t"]
        if (not 0 <= query - t <= RECORD_LOOKBACK_SECONDS or set(frame["records"]) != set(SERVICES)
                or set(frame["logs"]) != set(SERVICES)):
            raise ValueError("Invalid recording time or incomplete service inventory")
        if last_t is not None and t <= last_t:
            summary["repeatedOrOldEvaluations"] += 1
            continue
        if last_t is not None and t - last_t > CADENCE + 0.001:
            summary["recordingGaps"] += 1
            last_interruption = t
        last_t = t
        for service in SERVICES:
            annotation = window_labels(labels, t, service)
            if last_interruption is not None and last_interruption > t - WINDOW:
                annotation["exclusions"].append("COLLECTION_GAP_IN_SUPPORT")
            row = build_feature_window(service, t, frame["records"][service], log_window=frame["logs"][service],
                                       history=history[service], fill=fill,
                                       normal_confirmed=not annotation["exclusions"])
            decision = evaluate_availability(states[service], evaluated_at=query, **row["availability_input"])
            states[service] = decision.state
            rule_clear = decision.state.phase == "NORMAL" and decision.raw_score == 0 and decision.quality_reason is None
            if not rule_clear:
                row["normal_eligible"] = False
                row["admission_reasons"].append("AVAILABILITY_NOT_CONFIRMED_NORMAL")
            row["admission_reasons"].extend(annotation["exclusions"])
            row.update(runId=labels["runId"], queryUtc=frame["queryUtc"], labels=annotation,
                       availability_rule={"state": decision.state.phase, "reason": decision.quality_reason,
                                          "opened": decision.opened, "recovered": decision.recovered,
                                          "eligible_score": decision.eligible_score})
            history[service].append(row)
            # Full log poll reports and per-family scrape times remain addressable
            # in the evidence frame with the same run, query time and service.
            row.pop("log_window")
            row["source_quality"] = {k: v for k, v in row["source_quality"].items() if k != "source_times"}
            load = annotation["load"]
            service_load = summary["byLoadService"].setdefault(load, {})
            estimate = row["features"]["request_count_estimate"]["value"]
            for table, key in ((summary["byService"], service), (summary["byLoad"], load), (service_load, service)):
                counts = table.setdefault(key, Counter())
                counts.update(windows=1, scrapeReady=int(row["source_quality"]["window_ready"]),
                              validCore4=int(row["valid_core4"]), normalEligible=int(row["normal_eligible"]),
                              below50=int(estimate is not None and estimate < MIN_REQUESTS), unknownRequestCount=int(estimate is None))
            yield row


def _summary():
    return {"rounds": 0, "platformFaults": 0, "queryGaps": 0, "recordingGaps": 0,
            "repeatedOrOldEvaluations": 0, "byService": {}, "byLoad": {}, "byLoadService": {}}


def _line(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


@contextmanager
def _compressed(path):
    with path.open("xb") as file, gzip.GzipFile(filename="", fileobj=file, mode="wb", mtime=0) as stream:
        yield stream


def _sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(frames_path, labels, destination, fill="previous"):
    validate_labels(labels)
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    summary = _summary()
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "batch"
        stage.mkdir()
        start, end = unix(labels["startUtc"]), unix(labels["endUtc"])
        with frames_path.open(encoding="utf-8") as source, _compressed(stage / EVIDENCE) as archive:
            for line in source:
                frame = json.loads(line)
                query = unix(frame["queryUtc"])
                start, end = min(start, query, frame.get("t", query)), max(end, query)
                archive.write(_line(frame))
        # The driver labels its own activity; observation can continue after recovery.
        labels = {**labels, "startUtc": utc(start), "endUtc": utc(end)}
        with gzip.open(stage / EVIDENCE, "rb") as saved, _compressed(stage / SAMPLES) as samples:
            for row in derive(map(json.loads, saved), labels, fill, summary):
                samples.write(_line(row))
        if not summary["byService"]:
            raise ValueError("No service windows in this batch")
        manifest = {**labels, "schemaVersion": 1, "cadenceSeconds": CADENCE, "windowSeconds": WINDOW,
                    "maturitySeconds": MATURITY, "fill": fill, "summary": summary,
                    "sha256": {name: _sha256(stage / name) for name in (EVIDENCE, SAMPLES)}}
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stage.rename(destination)
    return summary


def replay(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (manifest["schemaVersion"], manifest["cadenceSeconds"], manifest["windowSeconds"],
            manifest["maturitySeconds"]) != (1, CADENCE, WINDOW, MATURITY):
        raise ValueError("Unsupported batch format or time policy")
    for name in (EVIDENCE, SAMPLES):
        if _sha256(directory / name) != manifest["sha256"][name]:
            raise ValueError(f"Checksum mismatch: {name}")
    summary = _summary()
    with gzip.open(directory / EVIDENCE, "rb") as source, gzip.open(directory / SAMPLES, "rb") as expected:
        for row in derive(map(json.loads, source), manifest, manifest["fill"], summary):
            if _line(row) != expected.readline():
                raise ValueError(f"Replay mismatch for {row['service.name']} at {row['window_end']}")
        if expected.readline() or summary != manifest["summary"]:
            raise ValueError("Replay totals differ from manifest")
    return summary


def _ordered_inputs(windows, evidence, include_source_times):
    rows = map(json.loads, windows)
    row = next(rows, None)
    for frame in map(json.loads, evidence):
        if "platformFault" in frame:
            yield frame
            continue
        # A repeated recording has a query frame but no new service windows.
        while row is not None and row["queryUtc"] == frame["queryUtc"]:
            if include_source_times:
                source = frame["records"][row["service.name"]]
                row["source_quality"]["source_times"] = source["source_times"]
            yield row
            row = next(rows, None)
    if row is not None:
        raise ValueError("A service window has no matching evidence frame")


@contextmanager
def verified_inputs(directory, *, include_source_times=False):
    """Verify the entire batch, then yield windows and failed polls in query order."""
    replay(directory)
    with gzip.open(directory / SAMPLES, "rb") as windows, gzip.open(directory / EVIDENCE, "rb") as evidence:
        yield _ordered_inputs(windows, evidence, include_source_times)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    build = actions.add_parser("pack")
    build.add_argument("--frames", required=True, type=Path)
    build.add_argument("--labels", required=True, type=Path)
    build.add_argument("--outage", type=Path, help="additional observed fault and recovery intervals")
    build.add_argument("--output", required=True, type=Path)
    build.add_argument("--fill", choices=("none", "previous", "window_mean"), default="previous")
    check = actions.add_parser("replay")
    check.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.command == "replay":
        summary = replay(args.directory)
    else:
        labels = json.loads(args.labels.read_text(encoding="utf-8"))
        if args.outage:
            extra = json.loads(args.outage.read_text(encoding="utf-8"))
            if extra.get("runId") != labels["runId"]:
                parser.error("Outage evidence belongs to a different run")
            for key in ("faults", "recoveries"):
                labels[key].extend(extra[key])
            labels["loads"].extend(extra.get("loads", []))
            ends = [unix(s["endUtc"]) for s in labels["loads"] + labels["recoveries"] + labels["faults"]]
            labels["endUtc"] = utc(max([unix(labels["endUtc"]), *ends]))
        labels.setdefault("reviewedUtc", utc(time.time()))
        summary = package(args.frames, labels, args.output, args.fill)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
