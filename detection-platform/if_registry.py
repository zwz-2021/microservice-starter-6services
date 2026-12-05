"""Local, trusted six-service IF bundles with replay shadow gates and atomic activation.

This module never trains a model or writes alert events. Shadow publication uses
the frozen release-validation rows, not the final test rows. Only locally produced
joblib files below the explicitly configured trusted root may be staged.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time

import numpy as np

from feature_batch import MATURITY
from feature_capture import WINDOW, unix, utc
from feature_window import CORE_FIELDS, MAX_AGE
from metrics_snapshot import SERVICES
from product_if_model import load_model


FILES = ("model.joblib", "model.json", "report.json", "split-plan.json")
MINIMUM_BLOCKS = {"fit": 256, "calibration": 100, "release_validation": 100}
LOADS = ("low", "medium", "high")
MAX_MODEL_AGE = 48 * 3600
MAX_SHADOW_AGE = 24 * 3600
MAX_VALIDATION_EXCEEDANCE = 0.10
POLICY = "six_service_if_release_v1"


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _bytes(document):
    return (json.dumps(document, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _at(value):
    stamp = time.time() if value is None else unix(value) if isinstance(value, str) else value
    if type(stamp) not in (int, float) or not math.isfinite(stamp):
        raise ValueError("Expected a finite decision time")
    return stamp


def _version(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Expected a SHA-256 model version")
    return value


def _atomic(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        with staged.open("wb") as stream:
            stream.write(_bytes(document))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staged, path)


class Registry:
    def __init__(self, root, trusted_root):
        self.trusted_root = Path(trusted_root).resolve()
        self.root = self._trusted(root)

    def _trusted(self, path):
        path = Path(path).resolve()
        if not path.is_relative_to(self.trusted_root):
            raise ValueError("Model paths must remain below the trusted local root")
        return path

    def _service(self, service):
        if service not in SERVICES:
            raise ValueError("Unknown business service")
        return self._trusted(self.root / service)

    @contextmanager
    def _lock(self, service):
        directory = self._service(service)
        directory.mkdir(parents=True, exist_ok=True)
        lock = directory / ".writer.lock"
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise RuntimeError("REGISTRY_BUSY: another writer or an unrecovered writer lock exists") from None
        try:
            os.close(fd)
            yield directory
        finally:
            lock.unlink()

    def _pointer(self, service):
        path = self._trusted(self._service(service) / "active.json")
        if not path.exists():
            return {"schemaVersion": 1, "service": service, "active": None, "previous": None}
        pointer = _read(path)
        if pointer.get("schemaVersion") != 1 or pointer.get("service") != service:
            raise ValueError("Invalid active model pointer")
        _version(pointer["active"])
        if pointer.get("previous") is not None:
            _version(pointer["previous"])
        return pointer

    def _bundle(self, service, version):
        directory = self._trusted(self._service(service) / "versions" / _version(version))
        hashes = {name: _digest(self._trusted(directory / name)) for name in FILES}
        if hashlib.sha256(_bytes(hashes)).hexdigest() != version:
            raise ValueError("Registered bundle checksum mismatch")
        manifest, report, plan = (_read(directory / name) for name in FILES[1:])
        metadata = manifest["metadata"]
        if (manifest["service"] != service or metadata.get("service") != service
                or metadata.get("usage") != "daily_candidate"
                or report["modelSha256"] != hashes["model.joblib"]
                or manifest["sha256"]["model.joblib"] != hashes["model.joblib"]
                or metadata["splitPlanSha256"] != hashes["split-plan.json"]
                or report["splitPlanSha256"] != hashes["split-plan.json"]
                or plan.get("schemaVersion") != 1
                or not metadata.get("updateAsOfUtc")):
            raise ValueError("Model, report and daily split plan do not agree")
        unix(metadata["trainingDataEndUtc"])
        if unix(metadata["updateAsOfUtc"]) != unix(plan["updateAsOfUtc"]):
            raise ValueError("Model and daily split decision times do not agree")
        model = load_model(directory, service=service)
        return model, manifest, report

    def stage(self, service, candidate, as_of=None):
        """Copy trusted local artifacts; content hashes identify one immutable version."""
        candidate = self._trusted(candidate)
        at = _at(as_of)
        with self._lock(service) as directory:
            versions = self._trusted(directory / "versions")
            versions.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=versions) as tmp:
                staging = Path(tmp) / "bundle"
                staging.mkdir()
                for name in FILES:
                    shutil.copyfile(self._trusted(candidate / name), staging / name)
                hashes = {name: _digest(staging / name) for name in FILES}
                version = hashlib.sha256(_bytes(hashes)).hexdigest()
                destination = versions / version
                installed = not destination.exists()
                if installed:
                    staging.rename(destination)
                try:
                    _, manifest, _ = self._bundle(service, version)
                    if unix(manifest["metadata"]["updateAsOfUtc"]) > at:
                        raise ValueError("Cannot stage a candidate from a future decision")
                except Exception:
                    if installed:
                        # The path is fixed below this registry and was created by this call.
                        shutil.rmtree(destination)
                    raise
        return {"service": service, "version": version, "status": "STAGED"}

    def _ready(self, service, version, at):
        model, manifest, report = self._bundle(service, version)
        metadata = manifest["metadata"]
        if at < unix(metadata["updateAsOfUtc"]):
            raise ValueError("MODEL_DECISION_IN_FUTURE")
        age = at - unix(metadata["trainingDataEndUtc"])
        if not 0 <= age <= MAX_MODEL_AGE:
            raise ValueError("MODEL_EXPIRED")
        return model, manifest, report

    def status(self, service, as_of=None):
        at, version = _at(as_of), None
        try:
            pointer = self._pointer(service)
            version = pointer["active"]
            if version is None:
                return {"service": service, "version": None, "state": "UNTRAINED", "mode": "rules_only",
                        "reason": "NO_ACTIVE_MODEL"}
            _, manifest, _ = self._ready(service, version, at)
            return {"service": service, "version": version, "previous": pointer.get("previous"),
                    "state": "READY", "mode": "if_only", "reason": None,
                    "trainingDataEndUtc": manifest["metadata"]["trainingDataEndUtc"]}
        except Exception as exc:
            return {"service": service, "version": version,
                    "state": "STALE" if str(exc) in ("MODEL_EXPIRED", "MODEL_DECISION_IN_FUTURE") else "FAILED",
                    "mode": "rules_only", "reason": str(exc)}

    def _assess(self, service, version, at):
        model, manifest, report = self._ready(service, version, at)
        cutoff = unix(manifest["metadata"]["updateAsOfUtc"])
        rows = [r for r in report["windows"] if r["role"] in MINIMUM_BLOCKS and r["selected"]]
        reasons, counts, coverage = [], {}, {}
        plan = _read(self._trusted(self._service(service) / "versions" / _version(version) / "split-plan.json"))
        if plan.get("qualification") == "smoke-only":
            reasons.append("SMOKE_ONLY_CAPTURE")
        previous_end = {}
        for row in sorted(rows, key=lambda r: unix(r["startUtc"])):
            left, right, role = unix(row["startUtc"]), unix(row["endUtc"]), row["role"]
            if abs(right - left - WINDOW) > 0.001 or row.get("reasons"):
                raise ValueError("Invalid selected training support")
            if left < cutoff - 86400 or right > cutoff - MATURITY:
                reasons.append("DAILY_WINDOW_OR_MATURITY_VIOLATION")
            if any(left < end for other, end in previous_end.items() if other != role):
                reasons.append("CROSS_ROLE_SUPPORT_OVERLAP")
            previous_end[role] = max(right, previous_end.get(role, right))
        fit = [r for r in rows if r["role"] == "fit"]
        if not fit or max(unix(r["endUtc"]) for r in fit) != unix(manifest["metadata"]["trainingDataEndUtc"]):
            raise ValueError("Training data age does not match the selected fit rows")
        for role, minimum in MINIMUM_BLOCKS.items():
            selected = sorted((r for r in rows if r["role"] == role), key=lambda r: unix(r["endUtc"]))
            last_end, blocks = None, 0
            by_load = {load: 0 for load in LOADS}
            for row in selected:
                left, right = unix(row["startUtc"]), unix(row["endUtc"])
                if last_end is None or left >= last_end:
                    last_end, blocks = right, blocks + 1
                    if row["load"] in by_load:
                        by_load[row["load"]] += 1
            counts[role], coverage[role] = blocks, by_load
            if blocks < minimum:
                reasons.append(f"INSUFFICIENT_{role.upper()}_BLOCKS")
            if not all(by_load.values()):
                reasons.append(f"INCOMPLETE_{role.upper()}_LOAD_COVERAGE")
            if role == "fit" and blocks != len(selected):
                reasons.append("OVERLAPPING_FIT_ROWS")
        validation = [r for r in rows if r["role"] == "release_validation"]
        vectors = [r["vector"] for r in validation]
        raw, scores = model.score(vectors)
        exceedance = float(np.mean(scores > 0.7)) if len(scores) else None
        if exceedance is None or exceedance > MAX_VALIDATION_EXCEEDANCE:
            reasons.append("VALIDATION_EXCEEDANCE_TOO_HIGH")
        return {"passed": not reasons, "reasons": list(dict.fromkeys(reasons)), "blocks": counts,
                "blocksByLoad": coverage, "validationWindows": len(validation),
                "validationExceedance": exceedance,
                "scores": [{"runId": row["runId"], "endUtc": row["endUtc"], "raw": float(value),
                            "score": float(score)} for row, value, score in zip(validation, raw, scores, strict=True)]}, vectors

    def _shadow_document(self, service, version, at):
        decision, vectors = self._assess(service, version, at)
        pointer = self._pointer(service)
        baseline = self.status(service, at)
        comparison = {"version": pointer["active"], "state": baseline["state"], "reason": baseline["reason"],
                      "raw": None, "scores": None}
        if baseline["state"] == "READY":
            model, _, _ = self._ready(service, pointer["active"], at)
            raw, scores = model.score(vectors)
            comparison.update(raw=raw.tolist(), scores=scores.tolist())
        return {"schemaVersion": 1, "policy": POLICY, "service": service, "version": version,
                "assessedAtUtc": utc(at), "source": "frozen_release_validation_replay",
                "minimumBlocks": MINIMUM_BLOCKS, "requiredLoads": list(LOADS),
                "maximumValidationExceedance": MAX_VALIDATION_EXCEEDANCE,
                "candidate": decision, "baseline": comparison, "emitsAlerts": False}

    def shadow(self, service, version, as_of=None):
        with self._lock(service) as directory:
            report = self._shadow_document(service, version, _at(as_of))
            _atomic(self._trusted(directory / "shadows" / f"{version}.json"), report)
        return report

    def promote(self, service, version, as_of=None):
        at = _at(as_of)
        with self._lock(service) as directory:
            try:
                if self._pointer(service)["active"] == version:
                    self._ready(service, version, at)
                    return {"service": service, "version": version, "status": "PROMOTED"}
                saved = _read(self._trusted(directory / "shadows" / f"{_version(version)}.json"))
                assessed = unix(saved["assessedAtUtc"])
                if not 0 <= at - assessed <= MAX_SHADOW_AGE:
                    raise ValueError("SHADOW_EXPIRED_OR_IN_FUTURE")
                # Recompute the decision, scores and baseline. A hand-edited passed
                # flag or an intervening activation cannot authorize publication.
                if saved != self._shadow_document(service, version, assessed):
                    raise ValueError("SHADOW_CHANGED_OR_BASELINE_CHANGED")
                decision, _ = self._assess(service, version, at)
                if not decision["passed"]:
                    return {"service": service, "version": version, "status": "REJECTED",
                            "reasons": decision["reasons"]}
            except Exception as exc:
                return {"service": service, "version": version, "status": "REJECTED", "reasons": [str(exc)]}
            pointer = self._pointer(service)
            if pointer["active"] != version:
                _atomic(directory / "active.json", {"schemaVersion": 1, "service": service,
                        "active": version, "previous": pointer["active"], "activatedUtc": utc(at), "action": "PROMOTE"})
        return {"service": service, "version": version, "status": "PROMOTED"}

    def rollback(self, service, as_of=None):
        at = _at(as_of)
        with self._lock(service) as directory:
            pointer = self._pointer(service)
            previous = pointer.get("previous")
            if previous is None:
                return {"service": service, "status": "REJECTED", "reasons": ["NO_PREVIOUS_MODEL"]}
            try:
                self._ready(service, previous, at)
            except Exception as exc:
                return {"service": service, "status": "REJECTED", "reasons": [str(exc)]}
            _atomic(directory / "active.json", {"schemaVersion": 1, "service": service, "active": previous,
                    "previous": pointer["active"], "activatedUtc": utc(at), "action": "ROLLBACK"})
        return {"service": service, "version": previous, "status": "ROLLED_BACK"}

    def score(self, row, as_of=None, *, shadow_version=None):
        """Predict one already-built feature window; no fitting or alert side effects."""
        service, at = row["service.name"], _at(as_of)
        state = self.status(service, at)
        version = shadow_version if shadow_version is not None else state["version"]
        result = {"service": service, "version": version, "state": state["state"], "mode": state["mode"],
                  "rawScore": None, "score": None, "reason": state["reason"], "shadow": shadow_version is not None}
        if shadow_version is None and state["state"] != "READY":
            return result
        try:
            model, _, _ = self._ready(service, version, at)
            query = unix(row["queryUtc"])
            if not 0 <= at - query <= MAX_AGE:
                raise ValueError("CAPTURE_STALE_OR_IN_FUTURE")
            if row["feature_version"] != "if_core4_v1" or not row["valid_core4"]:
                raise ValueError("CORE_FEATURES_UNAVAILABLE_OR_INCOMPATIBLE")
            fields = [row["features"][name] for name in CORE_FIELDS]
            if any(f["value"] is None or f["is_missing"] or f["source_time"] is None
                   or not 0 <= query - f["source_time"] <= MAX_AGE
                   or not 0 <= at - f["source_time"] <= MAX_AGE for f in fields):
                raise ValueError("CORE_SOURCE_MISSING_OR_STALE")
            if max(f["source_time"] for f in fields) - min(f["source_time"] for f in fields) > 15:
                raise ValueError("CORE_SOURCE_TIME_MISMATCH")
            raw, scores = model.score([[f["value"] for f in fields]])
            result.update(state="READY", mode="shadow" if shadow_version is not None else "if_only",
                          rawScore=float(raw[0]), score=float(scores[0]), reason=None)
        except Exception as exc:
            result.update(state="UNAVAILABLE", mode="rules_only", reason=str(exc))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--trusted-root", type=Path, default=Path(__file__).resolve().parents[1] / ".local")
    parser.add_argument("--service", choices=SERVICES, required=True)
    parser.add_argument("--as-of", help="explicit UTC decision time for reproducible local replay")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    stage = commands.add_parser("stage")
    stage.add_argument("candidate", type=Path)
    for action in ("shadow", "promote"):
        commands.add_parser(action).add_argument("version")
    commands.add_parser("rollback")
    score = commands.add_parser("score")
    score.add_argument("window", type=Path, help="one built feature-window JSON including queryUtc")
    args = parser.parse_args()
    try:
        registry = Registry(args.registry, args.trusted_root)
        if args.command == "stage":
            result = registry.stage(args.service, args.candidate, args.as_of)
        elif args.command in ("shadow", "promote"):
            result = getattr(registry, args.command)(args.service, args.version, args.as_of)
        elif args.command == "score":
            row = _read(args.window)
            if row["service.name"] != args.service:
                raise ValueError("Window service differs from requested service")
            result = registry.score(row, args.as_of)
        else:
            result = getattr(registry, args.command)(args.service, args.as_of)
    except Exception as exc:
        parser.exit(1, f"IF registry failed: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(result.get("status") == "REJECTED" or result.get("candidate", {}).get("passed") is False)


if __name__ == "__main__":
    raise SystemExit(main())
