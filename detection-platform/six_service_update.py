"""Audit and train six isolated daily IF candidates from one frozen capture plan.

This command never publishes a candidate. Every service must meet the unchanged
256/100/100 nonoverlapping-block gates and have an independent test window.
"""
import argparse
import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from feature_capture import unix, utc
from metrics_snapshot import SERVICES
from product_fit_update import LOCATIONS, PLAN, _location, _pin
from product_if_data import ROLES, prepare_splits
from product_if_model import load_model
from product_if_train import MINIMUM_BLOCKS, train


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _validate_protocol_roles(plan, archives):
    """Prevent a day-capture role being reassigned after seeing its observations."""
    smoke_only = plan.get("qualification") == "smoke-only"
    for batch in plan["batches"]:
        manifest = _read(archives[batch["runId"]] / "manifest.json")
        smoke_only = smoke_only or manifest.get("qualification") == "smoke-only"
        if "protocolSha256" not in manifest:
            continue  # Historical archives predate the frozen day protocol.
        digest = manifest["protocolSha256"]
        if (not isinstance(digest, str) or len(digest) != 64
                or any(letter not in "0123456789abcdef" for letter in digest)):
            raise ValueError("Invalid frozen capture protocol checksum")
        for owner in (plan, batch):
            if owner.get("protocolSha256", digest) != digest:
                raise ValueError("Frozen capture protocol checksum differs from split plan")
        for load in manifest["loads"]:
            if load.get("role") not in ROLES:
                raise ValueError("Protocol capture loads require their frozen roles")
            for segment in batch["segments"]:
                if segment["role"] == "excluded":
                    continue
                if (unix(load["startUtc"]) < unix(segment["endUtc"])
                        and unix(load["endUtc"]) > unix(segment["startUtc"])
                        and load["role"] != segment["role"]):
                    raise ValueError("Frozen capture load role differs from split assignment")
    return smoke_only


def run_update(plan_path, samples_root, workspace, *, as_of=None, check_only=False):
    """Return each service's independent result; a failure cannot train another's data."""
    plan = _read(plan_path)
    if as_of is not None:
        cutoff = utc(unix(as_of))
        if "updateAsOfUtc" in plan and unix(plan["updateAsOfUtc"]) != unix(cutoff):
            raise ValueError("The supplied cutoff differs from the frozen update plan")
        plan = {**plan, "updateAsOfUtc": cutoff}
    if "updateAsOfUtc" not in plan:
        raise ValueError("A daily update requires updateAsOfUtc or --as-of")
    plan["updateAsOfUtc"] = utc(unix(plan["updateAsOfUtc"]))
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    pinned_plan = workspace / PLAN
    _pin(pinned_plan, plan)
    runs = [item["runId"] for item in plan["batches"]]
    archives = {run: (Path(samples_root[run]) if isinstance(samples_root, Mapping)
                      else Path(samples_root) / run).resolve() for run in runs}
    smoke_only = _validate_protocol_roles(plan, archives)
    _pin(workspace / LOCATIONS, {run: _location(path, workspace) for run, path in archives.items()})
    digest = hashlib.sha256(pinned_plan.read_bytes()).hexdigest()
    results = {}
    for service in SERVICES:
        destination = workspace / service
        destination.mkdir(exist_ok=True)
        try:
            _, audit = prepare_splits(pinned_plan, archives, service=service, allow_empty_test=True)
            roles = audit["roles"]
            gaps = {role: max(0, minimum - roles[role]["nonOverlappingBlocks"])
                    for role, minimum in MINIMUM_BLOCKS.items()}
            blockers = [f"INSUFFICIENT_{role.upper()}_BLOCKS" for role, missing in gaps.items() if missing]
            if roles["test"]["selected"] < 1:
                blockers.append("INSUFFICIENT_TEST_WINDOWS")
            if smoke_only:
                blockers.append("SMOKE_ONLY_CAPTURE")
            coverage = {"service": service, "updateAsOfUtc": plan["updateAsOfUtc"],
                        "splitPlanSha256": digest, "publicationMinimumBlocks": MINIMUM_BLOCKS,
                        "roles": roles, "missingBlocks": gaps, "trainingBlockers": blockers}
            _pin(destination / "coverage.json", coverage)
            candidate = destination / "candidate"
            result = {**coverage, "status": "BLOCKED" if blockers else "READY_TO_TRAIN", "candidate": None}
            if not blockers:
                if candidate.exists():
                    report = _read(candidate / "report.json")
                    document = _read(candidate / "model.json")
                    if ((candidate / "split-plan.json").read_bytes() != pinned_plan.read_bytes()
                            or report["splitPlanSha256"] != digest
                            or document["metadata"]["splitPlanSha256"] != digest
                            or report["modelSha256"] != document["sha256"]["model.joblib"]):
                        raise ValueError("Existing candidate uses a different or incomplete plan")
                    load_model(candidate, service=service)
                elif not check_only:
                    train(pinned_plan, archives, candidate, service=service)
                if candidate.exists():
                    result.update(status="OFFLINE_CANDIDATE", candidate=str(candidate))
            results[service] = result
        except Exception as error:
            # Keep evidence and other services' results; no candidate is activated here.
            results[service] = {"service": service, "status": "FAILED", "candidate": None,
                                "reason": type(error).__name__, "detail": str(error)}
    result = {"updateAsOfUtc": plan["updateAsOfUtc"], "splitPlanSha256": digest,
              "services": results, "publicationPerformed": False}
    # Checks and training can reuse the same pinned inputs; preserve each outcome.
    name = "check-results.json" if check_only else "update-results.json"
    with TemporaryDirectory(dir=workspace) as temp:
        status_path = Path(temp) / name
        status_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                               encoding="utf-8")
        os.replace(status_path, workspace / name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--samples", type=Path, help="root containing runId archive directories")
    inputs.add_argument("--locations", type=Path, help="runId-to-path JSON, paths relative to this JSON")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--as-of", help="UTC update cutoff, required if absent from the plan")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    samples = args.samples
    if args.locations:
        samples = {run: (args.locations.resolve().parent / path).resolve()
                   for run, path in _read(args.locations).items()}
    result = run_update(args.plan, samples, args.workspace, as_of=args.as_of, check_only=args.check_only)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(any(item["status"] == "FAILED" for item in result["services"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
