"""Fit, calibrate and reload a trusted offline Product Isolation Forest bundle."""
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from tempfile import TemporaryDirectory

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

from feature_window import CORE_FIELDS
from metrics_snapshot import SERVICES


SEED = 42
QUANTILE = 0.95
FORMAT = {
    "schemaVersion": 1,
    "service": "product-service",
    "featureVersion": "if_core4_v1",
    "features": list(CORE_FIELDS),
    "units": ["requests/second", "seconds", "ratio", "ratio"],
    "preprocessing": {"transform": "none", "imputation": "none"},
    "rawScore": {"method": "score_samples", "moreAnomalous": "lower"},
    "calibration": {"method": "piecewise_linear", "input": "-score_samples", "moreAnomalous": "higher",
                    "thresholdQuantile": QUANTILE,
                    "quantileMethod": "linear", "thresholdScore": 0.7},
}


def _versions():
    packages = ("scikit-learn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals")
    return {"python": platform.python_version(), **{name: version(name) for name in packages}}


def _vectors(values):
    matrix = np.asarray(values)
    if matrix.shape == (0,):
        return np.empty((0, len(CORE_FIELDS)))
    if (matrix.ndim != 2 or matrix.shape[1] != len(CORE_FIELDS)
            or matrix.dtype.kind not in "fiu" or not np.isfinite(matrix).all()
            or np.any(matrix < 0) or np.any(matrix[:, 2:] > 1)):
        raise ValueError("Expected finite, nonnegative core4 vectors with 5xx and CPU ratios in [0,1]")
    return matrix


@dataclass(frozen=True)
class ProductIFModel:
    forest: IsolationForest
    low: float
    threshold: float
    upper: float

    def __post_init__(self):
        if not (np.isfinite([self.low, self.threshold, self.upper]).all()
                and self.low < self.threshold < self.upper):
            raise ValueError("Degenerate calibration: require finite anchors L < T < U")

    @property
    def anchors(self):
        return {"L": self.low, "T": self.threshold, "U": self.upper}

    def calibrate(self, raw_scores):
        anomaly = -np.asarray(raw_scores, dtype=float)
        if not np.isfinite(anomaly).all():
            raise ValueError("Raw scores must be finite")
        mapped = np.interp(anomaly, [self.low, self.threshold, self.upper], [0.0, 0.7, 1.0])
        # Preserve the strict threshold comparison even one ULP above T.
        return np.where(anomaly > self.threshold, np.maximum(mapped, np.nextafter(0.7, 1.0)), mapped)

    def score(self, vectors):
        matrix = _vectors(vectors)
        raw = self.forest.score_samples(matrix) if len(matrix) else np.empty(0)
        return raw, self.calibrate(raw)


def fit_model(fit_vectors, calibration_vectors):
    fit, calibration = _vectors(fit_vectors), _vectors(calibration_vectors)
    if min(len(fit), len(calibration)) < 2:
        raise ValueError("Fit and calibration each require at least two eligible windows")
    forest = IsolationForest(n_estimators=200, max_samples=min(256, len(fit)), max_features=1.0,
                             contamination="auto", bootstrap=False, random_state=SEED,
                             n_jobs=1, warm_start=False)
    forest.fit(fit)
    anomaly = -forest.score_samples(calibration)
    low, threshold = map(float, np.quantile(anomaly, [0.5, QUANTILE], method="linear"))
    return ProductIFModel(forest, low, threshold, threshold + (threshold - low))


def save_model(model, directory, metadata, *, service="product-service"):
    """Save a new artifact; model.json is installed last and marks the pair complete."""
    if service not in SERVICES:
        raise ValueError("Expected one of the six business services")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as tmp:
        binary = Path(tmp) / "model.joblib"
        manifest = Path(tmp) / "model.json"
        joblib.dump({"forest": model.forest, "anchors": model.anchors}, binary, compress=3)
        with binary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        document = {**FORMAT, "service": service, "versions": _versions(), "sha256": {"model.joblib": digest},
                    "parameters": model.forest.get_params(), "anchors": model.anchors,
                    "metadata": metadata}
        manifest.write_text(json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False)
                            + "\n", encoding="utf-8")
        # Both links fail on collision. A failed second link only rolls back our own file.
        os.link(binary, directory / binary.name)
        try:
            os.link(manifest, directory / manifest.name)
        except OSError:
            (directory / binary.name).unlink()
            raise


def load_model(directory, *, service="product-service"):
    """Load only locally trusted joblib artifacts. The manifest checksum detects corruption."""
    if service not in SERVICES:
        raise ValueError("Expected one of the six business services")
    directory = Path(directory)
    manifest = json.loads((directory / "model.json").read_text(encoding="utf-8"))
    expected = {**FORMAT, "service": service}
    if any(manifest.get(key) != value for key, value in expected.items()):
        raise ValueError("Unsupported Product model or feature/calibration contract")
    if manifest["versions"] != _versions():
        raise ValueError("Model dependency versions differ from this runtime")
    with (directory / "model.joblib").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["sha256"]["model.joblib"]:
            raise ValueError("Model checksum mismatch")
        stream.seek(0)
        payload = joblib.load(stream)
    forest, anchors = payload["forest"], payload["anchors"]
    if (not isinstance(forest, IsolationForest) or forest.n_features_in_ != len(CORE_FIELDS)
            or forest.get_params() != manifest["parameters"] or anchors != manifest["anchors"]):
        raise ValueError("Estimator or calibration differs from the model manifest")
    return ProductIFModel(forest, anchors["L"], anchors["T"], anchors["U"])
