"""Train and evaluate the Phase 3.6 offline Product model from a frozen split plan."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from feature_window import CORE_FIELDS
from product_if_data import prepare_splits
from product_if_model import fit_model, load_model, save_model


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLAN = ROOT / "experiments" / "product-if-split.json"
DEFAULT_SAMPLES = ROOT / "experiments" / "samples"
MINIMUM_BLOCKS = {"fit": 256, "calibration": 100, "release_validation": 100}


def _feature_ranges(matrix):
    return {name: {"min": float(column.min()), "max": float(column.max())}
            for name, column in zip(CORE_FIELDS, matrix.T, strict=True)}


def train(plan_path, samples_root, output, *, service="product-service"):
    """Write one complete, immutable offline candidate in a new directory."""
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "candidate"
        stage.mkdir()
        plan = stage / "split-plan.json"
        plan.write_text(Path(plan_path).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        selected, audit = prepare_splits(plan, samples_root, service=service)
        matrices = {role: np.array([row["vector"] for row in rows]) for role, rows in selected.items()}
        model = fit_model(matrices["fit"], matrices["calibration"])
        ranges = _feature_ranges(matrices["fit"])
        metadata = {
            "usage": "daily_candidate" if "updateAsOfUtc" in audit else "offline_prototype",
            "service": service, "splitPlan": plan.name,
            "updateAsOfUtc": audit.get("updateAsOfUtc"),
            "trainingDataEndUtc": max(row["endUtc"] for row in selected["fit"]),
            "splitPlanSha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
            "fitWindows": len(matrices["fit"]), "calibrationWindows": len(matrices["calibration"]),
            "fitFeatureRanges": ranges,
            "constantFitFeatures": [name for name, extent in ranges.items() if extent["min"] == extent["max"]],
        }
        save_model(model, stage, metadata, service=service)
        restored = load_model(stage, service=service)

        # Score the holdouts only after freezing the estimator and its calibration.
        scores = {}
        for role in ("release_validation", "test"):
            matrix = matrices[role]
            before = model.score(matrix)
            raw, calibrated = restored.score(matrix)
            if not (np.array_equal(before[0], raw) and np.array_equal(before[1], calibrated)):
                raise ValueError(f"Model reload changed {role} scores")
            for row, value, score in zip(selected[role], raw, calibrated, strict=True):
                scores[row["runId"], row["endUtc"]] = (float(value), float(score))
            audit["roles"][role]["scores"] = {
                "count": len(raw), "rawMin": float(raw.min()), "rawMax": float(raw.max()),
                "calibratedMin": float(calibrated.min()), "calibratedMax": float(calibrated.max()),
                "above0_7": int((calibrated > 0.7).sum()), "reloadIdentical": True,
            }
        for row in audit["windows"]:
            if row["role"] in ("release_validation", "test"):
                row["scoreSamples"], row["calibratedScore"] = scores.get((row["runId"], row["endUtc"]), (None, None))

        for role, matrix in matrices.items():
            audit["roles"][role]["featureRanges"] = _feature_ranges(matrix)
        model_manifest = json.loads((stage / "model.json").read_bytes())
        audit["modelSha256"] = model_manifest["sha256"]["model.joblib"]
        audit["splitPlanSha256"] = metadata["splitPlanSha256"]
        audit["publicationSampleCoverage"] = {
            role: {"required": required, "observed": audit["roles"][role]["nonOverlappingBlocks"],
                   "sufficient": audit["roles"][role]["nonOverlappingBlocks"] >= required}
            for role, required in MINIMUM_BLOCKS.items()
        }
        (stage / "report.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False)
                                           + "\n", encoding="utf-8")
        stage.rename(output)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default=DEFAULT_PLAN, type=Path, help="frozen batch/time assignments")
    parser.add_argument("--samples", default=DEFAULT_SAMPLES, type=Path, help="root of archived batches")
    parser.add_argument("--output", required=True, type=Path, help="new directory for model, plan and report")
    args = parser.parse_args()
    report = train(args.plan, args.samples, args.output)
    print(json.dumps({"output": str(args.output), "publicationSampleCoverage": report["publicationSampleCoverage"],
                      "independentTest": report["roles"]["test"]["scores"]}, indent=2))


if __name__ == "__main__":
    main()
