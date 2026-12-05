"""Check mature Product fit archives against the frozen holdouts and retrain an offline candidate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from feature_capture import WINDOW, unix, utc
from product_if_data import ROLES, prepare_splits
from product_if_model import load_model
from product_if_train import DEFAULT_PLAN, DEFAULT_SAMPLES, MINIMUM_BLOCKS, train


PLAN = "update-plan.json"
LOCATIONS = "archive-locations.json"


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _pin(path, document):
    """Create an immutable JSON input or accept an identical retry in the same workspace."""
    content = (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    with TemporaryDirectory(dir=path.parent) as tmp:
        source = Path(tmp) / path.name
        source.write_bytes(content)
        try:
            os.link(source, path)
        except FileExistsError:
            if _json(path) != document:
                raise ValueError(f"Different {path.name} already exists; use a new workspace") from None


def _location(path, relative_to):
    try:
        return Path(os.path.relpath(path, relative_to)).as_posix()
    except ValueError:  # Windows archives can reside on a different drive.
        return path.as_posix()


def _fit_batch(directory):
    text = (directory / "manifest.json").read_text(encoding="utf-8")
    manifest = json.loads(text)
    if (not manifest["loads"] or manifest["faults"] or manifest["recoveries"]
            or manifest.get("protocol", {}).get("role", "fit") != "fit"
            or any(item.get("role", "fit") != "fit" for item in manifest["loads"])):
        raise ValueError("New fit archives must contain normal fit workload labels")
    item = {"runId": manifest["runId"], "manifestSha256": hashlib.sha256(text.encode()).hexdigest(),
            "segments": [{"role": "fit", "startUtc": manifest["startUtc"], "endUtc": manifest["endUtc"]}]}
    start, end = unix(manifest["startUtc"]), unix(manifest["endUtc"])
    process_start = manifest.get("productProcessStartedUtc")
    warmup_end = manifest.get("warmupCompletedUtc")
    if not (process_start or warmup_end):
        raise ValueError("New fit archive requires the Product start or observed warmup completion time")
    ready = max(unix(process_start) + WINDOW if process_start else start,
                unix(warmup_end) if warmup_end else start)
    exclusions = []
    if ready > start:
        exclusions.append({"startUtc": utc(start), "endUtc": utc(min(end, ready)), "reason": "STARTUP_WARMUP"})
    for interval in manifest.get("invalidOrIncompleteIntervals", []):
        exclusions.append({"startUtc": interval["startUtc"], "endUtc": interval["endUtc"],
                           "reason": interval.get("reason") or "PRODUCT_LOAD_UNCONFIRMED"})
    item["exclusions"] = exclusions
    return item


def _evaluate(plan, archives, workspace, check_only):
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    plan_path = workspace / PLAN
    _pin(plan_path, plan)
    _pin(workspace / LOCATIONS, {run: _location(path, workspace) for run, path in archives.items()})
    _, audit = prepare_splits(plan_path, archives)
    roles = {role: audit["roles"][role] for role in ROLES}
    # Show observed zeroes for declared steady loads which failed to yield a block.
    for batch in plan["batches"]:
        loads = _json(archives[batch["runId"]] / "manifest.json")["loads"]
        for segment in batch["segments"]:
            if segment["role"] in roles:
                blocks = roles[segment["role"]]["nonOverlappingBlocksByLoad"]
                for load in loads:
                    if (unix(load["startUtc"]) < unix(segment["endUtc"])
                            and unix(load["endUtc"]) > unix(segment["startUtc"])):
                        blocks.setdefault(load["load"], 0)
    gaps = {role: max(0, required - roles[role]["nonOverlappingBlocks"])
            for role, required in MINIMUM_BLOCKS.items()}
    blockers = []
    if gaps["fit"]:
        blockers.append("INSUFFICIENT_NONOVERLAPPING_FIT_BLOCKS")
    for role, minimum in (("calibration", 2), ("release_validation", 1), ("test", 1)):
        if roles[role]["selected"] < minimum:
            blockers.append(f"INSUFFICIENT_{role.upper()}_WINDOWS")
    summary = {"updateAsOfUtc": audit["updateAsOfUtc"], "roles": roles,
               "splitPlanSha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
               "publicationMinimumBlocks": MINIMUM_BLOCKS, "missingBlocks": gaps,
               "trainingBlockers": blockers}
    _pin(workspace / "coverage.json", summary)
    candidate = workspace / "candidate"
    if blockers:
        status = "BLOCKED"
    elif candidate.exists():
        model_doc = _json(candidate / "model.json")
        report = _json(candidate / "report.json")
        if ((candidate / "split-plan.json").read_bytes() != plan_path.read_bytes()
                or report["splitPlanSha256"] != summary["splitPlanSha256"]
                or report["modelSha256"] != model_doc["sha256"]["model.joblib"]):
            raise ValueError("Existing candidate is incomplete or uses a different plan")
        load_model(candidate)
        status = "OFFLINE_CANDIDATE"
    elif (workspace / "fit-failure.json").exists():
        return {**summary, "status": "BLOCKED", "trainingBlockers": ["DEGENERATE_CALIBRATION"], "candidate": None}
    elif check_only:
        status = "READY_TO_TRAIN"
    else:
        try:
            train(plan_path, archives, candidate)
        except ValueError as exc:
            if "Degenerate calibration" not in str(exc):
                raise
            _pin(workspace / "fit-failure.json", {"reason": "DEGENERATE_CALIBRATION"})
            return {**summary, "status": "BLOCKED", "trainingBlockers": ["DEGENERATE_CALIBRATION"], "candidate": None}
        status = "OFFLINE_CANDIDATE"
    return {**summary, "status": status, "candidate": str(candidate) if status == "OFFLINE_CANDIDATE" else None}


def run_update(base_plan, base_samples, fit_batches, as_of, workspace, *, check_only=False):
    """Append whole fit batches; the base plan's roles, dates and pins are preserved verbatim."""
    base = _json(Path(base_plan))
    if "updateAsOfUtc" in base or not fit_batches:
        raise ValueError("Supply the frozen baseline plan and at least one new fit archive")
    batches = list(base["batches"])
    archives = {item["runId"]: (Path(base_samples) / item["runId"]).resolve() for item in batches}
    for directory in fit_batches:
        directory = Path(directory).resolve()
        item = _fit_batch(directory)
        if item["runId"] in archives:
            raise ValueError(f"Cannot reassign a frozen or duplicate run: {item['runId']}")
        batches.append(item)
        archives[item["runId"]] = directory
    plan = {**base, "updateAsOfUtc": utc(unix(as_of)), "batches": batches}
    return _evaluate(plan, archives, workspace, check_only)


def replay_update(source, workspace, *, check_only=False):
    source = Path(source).resolve()
    if hashlib.sha256((source / PLAN).read_bytes()).hexdigest() != _json(source / "coverage.json")["splitPlanSha256"]:
        raise ValueError("Update plan checksum mismatch")
    plan = _json(source / PLAN)
    archives = {run: (source / path).resolve() for run, path in _json(source / LOCATIONS).items()}
    if "updateAsOfUtc" not in plan or set(archives) != {b["runId"] for b in plan["batches"]}:
        raise ValueError("Expected a daily update plan with matching archive locations")
    return _evaluate(plan, archives, workspace, check_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--base-samples", type=Path, default=DEFAULT_SAMPLES)
    parser.add_argument("--fit-batch", type=Path, action="append", help="sealed fit archive (repeatable)")
    parser.add_argument("--as-of", help="UTC decision time with explicit offset")
    parser.add_argument("--workspace", type=Path, required=True, help="directory for this exact cutoff and plan")
    parser.add_argument("--replay-from", type=Path, help="read a saved plan and its archive locator")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.replay_from:
        if args.fit_batch or args.as_of:
            parser.error("Use --replay-from alone or supply --fit-batch and --as-of")
        result = replay_update(args.replay_from, args.workspace, check_only=args.check_only)
    else:
        if not args.fit_batch or not args.as_of:
            parser.error("--fit-batch and --as-of are required")
        result = run_update(args.base_plan, args.base_samples, args.fit_batch, args.as_of,
                            args.workspace, check_only=args.check_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
