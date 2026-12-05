"""Predict active and optional shadow IF models from the live six-service capture.

No fitting, publication or alert writes occur here. --replay evaluates age against
the archived query clock; the default evaluates source/model age against now.
"""
import argparse
import json
from pathlib import Path
import time

from feature_capture import unix
from feature_window import CORE_FIELDS
from if_registry import Registry
from metrics_snapshot import SERVICES
from rule_stream import _inputs, read_frames


def stream_if(capture, registry, *, follow=False, shadow_versions=None, replay=False, clock=time.time, emit=print):
    shadows = shadow_versions or {}
    if set(shadows) - set(SERVICES):
        raise ValueError("Unknown shadow business service")
    summary = {"windows": 0, "platformFaults": 0, "activeScored": 0, "shadowScored": 0, "replay": bool(replay)}
    last_query, at = None, None
    with Path(capture).open("rb") as stream:
        for row in _inputs(read_frames(stream, follow), Path(capture).name):
            if "platformFault" in row:
                summary["platformFaults"] += 1
                emit(json.dumps({"runId": row["runId"], "queryUtc": row["queryUtc"],
                                 "platformFault": row["platformFault"], "mode": "rules_only",
                                 "score": None, "emitsAlerts": False, "replay": bool(replay)}, separators=(",", ":")))
                continue
            if row["queryUtc"] != last_query:
                last_query = row["queryUtc"]
                at = unix(last_query) if replay else clock()
            service = row["service.name"]
            active = registry.score(row, at)
            shadow = registry.score(row, at, shadow_version=shadows[service]) if service in shadows else None
            result = {"runId": row["runId"], "queryUtc": row["queryUtc"], "service": service,
                      "windowEnd": row["window_end"], "featureVersion": row["feature_version"],
                      "qualityReasons": list(dict.fromkeys(reason for field in CORE_FIELDS
                                               for reason in row["features"][field]["missing_reasons"])),
                      "active": active, "shadow": shadow, "emitsAlerts": False, "replay": bool(replay)}
            emit(json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
            summary["windows"] += 1
            summary["activeScored"] += int(active["score"] is not None)
            summary["shadowScored"] += int(shadow is not None and shadow["score"] is not None)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--trusted-root", type=Path, default=Path(__file__).resolve().parents[1] / ".local")
    parser.add_argument("--shadow", action="append", default=[], metavar="SERVICE=VERSION")
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    shadows = {}
    for pair in args.shadow:
        service, separator, version = pair.partition("=")
        if not separator or service not in SERVICES or service in shadows:
            parser.error("--shadow requires one known SERVICE=VERSION per service")
        shadows[service] = version
    try:
        summary = stream_if(args.frames, Registry(args.registry, args.trusted_root), follow=args.follow,
                            shadow_versions=shadows, replay=args.replay, emit=lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        return
    except Exception as exc:
        parser.exit(1, f"IF stream failed: {exc}\n")
    print(json.dumps({"summary": summary, "emitsAlerts": False}))


if __name__ == "__main__":
    main()
