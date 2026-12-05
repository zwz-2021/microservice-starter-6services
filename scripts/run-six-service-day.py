"""Prepare, run and seal a bounded local six-service normal-data collection day.

Uses a new Compose project and new volumes. Never removes containers or data.
All evidence and private runtime configuration stay under the ignored .local/.
"""
import argparse
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import runpy
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "detection-platform"))
from feature_batch import MATURITY, package, replay
from feature_capture import unix, utc
from log_record import normalize_timestamp
from metrics_snapshot import SERVICES

FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
DEMO = runpy.run_path(str(ROOT / "scripts/populate-local-demo.py"))
atomic = DEMO["atomic_json"]


def local_directory(value):
    path = Path(value).resolve()
    if not path.is_relative_to(ROOT / ".local") or not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,70}", path.name):
        raise ValueError("Use a uniquely named lowercase run directory inside .local")
    return path


def command(args, *, env=None, timeout=180):
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=timeout, creationflags=FLAGS)
    if result.returncode:
        # Docker diagnostics can include interpolated environment values.
        raise RuntimeError(f"{args[0]} command failed (exit {result.returncode}); no private output printed")
    return result.stdout.strip()


def compose(info, *args):
    env = dict(os.environ, **{key: str(value) for key, value in info["environment"].items()})
    return command(["docker", "compose", "-p", info["project"], "--env-file", info["envFile"],
                    "-f", str(ROOT / "compose.yaml"), "-f", str(ROOT / "compose.log-files.yaml"),
                    "-f", str(Path(info["runDir"]) / "compose.json"), *args], env=env)


def verify_config(info):
    config = json.loads(compose(info, "config", "--format", "json"))
    if set(config["services"]) != set(SERVICES) | {"mysql", "prometheus", "jaeger"}:
        raise ValueError("Expected exactly six business services and three existing infrastructure services")
    expected = {**{svc: info["firstPort"] + i for i, svc in enumerate(SERVICES)},
                "prometheus": info["prometheusPort"], "jaeger": info["jaegerPort"]}
    for service, config_service in config["services"].items():
        ports = config_service.get("ports", [])
        if len(ports) != int(service in expected) or any(
                p.get("host_ip") != "127.0.0.1" or int(p["published"]) != expected[service] for p in ports):
            raise ValueError(f"Unexpected port binding: {service}")
    for name in ("mysql-data", "prometheus-data"):
        volume = config["volumes"][name]
        if volume.get("external") or volume["name"] != info["project"] + "_" + name:
            raise ValueError("Collection must own fresh project volumes")
    return {"project": config["name"], "ports": expected, "isolatedVolumes": True}


def prepare(run, env_file, image_prefix, first_port, prometheus_port, jaeger_port):
    if (run / "runtime.json").exists():
        raise FileExistsError("This run is already prepared; use run/status or a new directory")
    host = os.environ.get("DOCKER_HOST") or command(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"])
    if not host.startswith(("npipe://", "unix://")):
        raise ValueError("A local Docker engine is required")
    env_file = Path(env_file).resolve()
    if not env_file.is_file():
        raise FileNotFoundError("Prepare private credentials with infrastructure/provision.py first")
    ports = [*(first_port + i for i in range(6)), prometheus_port, jaeger_port]
    if len(set(ports)) != 8 or any(not 1024 <= p <= 65535 for p in ports):
        raise ValueError("Expected eight distinct unprivileged ports")
    for port in ports:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    if command(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + run.name]):
        raise ValueError("Compose project already exists; choose a fresh run directory")
    existing_volumes = command(["docker", "volume", "ls", "--format", "{{.Name}}"]).splitlines()
    if any(run.name + "_" + name in existing_volumes for name in ("mysql-data", "prometheus-data")):
        raise ValueError("Project volumes already exist; choose a fresh run directory")
    images = {svc: command(["docker", "image", "inspect", image_prefix + "-" + svc + ":latest",
                           "--format", "{{.Id}}"] ) for svc in SERVICES}
    run.mkdir(parents=True, exist_ok=True)
    for service in SERVICES:
        (run / "logs" / service).mkdir(parents=True, exist_ok=True)
    override = {"services": {svc: {"image": image_id} for svc, image_id in images.items()}}
    override["services"]["payment-service"]["ports"] = [f"127.0.0.1:{first_port + 5}:8086"]
    atomic(run / "compose.json", override)
    environment = {svc.upper().replace("-SERVICE", "") + "_HOST_PORT": first_port + i
                   for i, svc in enumerate(SERVICES[:5])}
    environment.update(OBS_LOG_ROOT=(run / "logs").as_posix(), PROMETHEUS_HOST_PORT=prometheus_port,
                       JAEGER_UI_HOST_PORT=jaeger_port)
    info = {"project": run.name, "runDir": str(run), "envFile": str(env_file), "environment": environment,
            "firstPort": first_port, "prometheusPort": prometheus_port, "jaegerPort": jaeger_port,
            "images": images, "preparedUtc": utc(time.time())}
    checked = verify_config(info)
    atomic(run / "runtime.json", info)
    atomic(run / "preflight.json", checked)
    return checked


def load_runtime(run):
    info = json.loads((run / "runtime.json").read_bytes())
    if info["project"] != run.name or Path(info["runDir"]).resolve() != run:
        raise ValueError("Runtime identity does not match the selected directory")
    verify_config(info)
    return info


def segments_for(manifest):
    """Use recorded, preassigned roles; never relabel by observed model scores."""
    segments = []
    cursor = manifest["startUtc"]
    def append(role, left, right):
        if unix(right) <= unix(left):
            return
        if segments and segments[-1]["role"] == role and unix(segments[-1]["endUtc"]) == unix(left):
            segments[-1]["endUtc"] = right
        else:
            item = {"role": role, "startUtc": left, "endUtc": right}
            if role == "excluded":
                item["reason"] = "OUTSIDE_COMPLETED_WORKLOAD"
            segments.append(item)
    for load in manifest["loads"]:
        if unix(load["startUtc"]) < unix(cursor):
            raise ValueError("Workload labels overlap")
        append("excluded", cursor, load["startUtc"])
        if load["role"] not in ("fit", "calibration", "release_validation", "test"):
            raise ValueError("Unknown assigned workload role")
        append(load["role"], load["startUtc"], load["endUtc"])
        cursor = load["endUtc"]
    append("excluded", cursor, manifest["endUtc"])
    return segments


def reconcile(run, labels):
    fixture = json.loads((run / "fixture.json").read_bytes())
    routes = fixture["routesByService"]
    evidence = []
    with closing(sqlite3.connect(f"file:{(run / 'logs.sqlite').as_posix()}?mode=ro", uri=True)) as db:
        for load in labels["loads"]:
            counts = {}
            for service in SERVICES:
                count = db.execute("""SELECT COUNT(*) FROM log_events WHERE service=? AND route=?
                    AND http_method='GET' AND status=200 AND timestamp>=? AND timestamp<?""",
                    (service, routes[service], normalize_timestamp(load["startUtc"]),
                     normalize_timestamp(load["endUtc"]))).fetchone()[0]
                counts[service] = count
            successes = load.get("successesByService", {})
            matched = all(counts[svc] == successes.get(svc, -1) for svc in SERVICES)
            evidence.append({"startUtc": load["startUtc"], "endUtc": load["endUtc"],
                             "driver": successes, "logs": counts, "matched": matched})
            if not matched:
                # Retain the original label and counts separately; fail normal admission.
                load["successes"] = 0
                load["reviewReason"] = "BUSINESS_LOG_RECONCILIATION_FAILED"
    return evidence


def finalize(run):
    state_file = run / "run-state.json"
    if state_file.exists() and json.loads(state_file.read_bytes()).get("state") in ("STARTING", "COLLECTING"):
        raise ValueError("The collector is still active; request a supervised stop before sealing")
    if (run / "sealed").exists():
        raise FileExistsError("Batch is already sealed; use feature_batch.py replay")
    labels = json.loads((run / "labels.json").read_bytes())
    protocol_bytes = (run / "protocol.json").read_bytes()
    protocol = json.loads(protocol_bytes)
    if (hashlib.sha256(protocol_bytes).hexdigest() != labels.get("protocolSha256")
            or protocol["phaseScale"] != labels.get("phaseScale")):
        raise ValueError("Frozen workload protocol changed")
    previous_step = -1
    for load in labels["loads"]:
        index = load["step"]
        if type(index) is not int or not previous_step <= index < len(protocol["steps"]):
            raise ValueError("Workload steps are invalid or out of order")
        planned = protocol["steps"][index]
        if any(load[field] != planned[field] for field in ("role", "load", "targetRequestsPerSecondPerService")):
            raise ValueError("Observed workload roles differ from the frozen protocol")
        previous_step = index
    if not labels.get("endUtc") or not labels["loads"]:
        raise ValueError("No completed workload intervals to seal")
    if time.time() < unix(labels["endUtc"]) + MATURITY:
        raise ValueError("Wait 180 seconds after workload end for mature labels")
    checked = reconcile(run, labels)
    atomic(run / "reconciliation.json", checked)
    labels["reviewedUtc"] = utc(time.time())
    atomic(run / "reviewed-labels.json", labels)
    summary = package(run / "frames.jsonl", labels, run / "sealed", fill="none")
    replay(run / "sealed")
    text = (run / "sealed/manifest.json").read_text(encoding="utf-8")
    manifest = json.loads(text)
    plan = {"schemaVersion": 1, "updateAsOfUtc": labels["reviewedUtc"],
            "protocolSha256": labels["protocolSha256"], "qualification": labels["qualification"], "batches": [{
        "runId": manifest["runId"], "manifestSha256": hashlib.sha256(text.encode()).hexdigest(),
        "segments": segments_for(manifest)}]}
    atomic(run / "split-plan.json", plan)
    atomic(run / "archive-locations.json", {run.name: str(run / "sealed")})
    atomic(run / "capture-summary.json", summary)
    return summary


def run_capture(run, scale):
    info = load_runtime(run)
    if (run / "run-state.json").exists() or (run / "STOP").exists():
        raise ValueError("Run was already started/stopped; preserve it and prepare a fresh run")
    state = {"state": "STARTING", "startedUtc": utc(time.time()), "phaseScale": scale}
    atomic(run / "run-state.json", state)
    children, streams = [], []
    def launch(name, args):
        stream = (run / (name + ".log")).open("x", encoding="utf-8")
        streams.append(stream)
        proc = subprocess.Popen([sys.executable, "-B", "-u", *map(str, args)], cwd=ROOT,
                                stdout=stream, stderr=subprocess.STDOUT, creationflags=FLAGS)
        children.append(proc)
        return proc
    opener = build_opener(ProxyHandler({}))
    try:
        compose(info, "up", "-d", "--no-build", "--pull", "never")
        deadline = time.monotonic() + 300
        for i in range(6):
            url = f"http://127.0.0.1:{info['firstPort'] + i}/actuator/health"
            while True:
                try:
                    with opener.open(url, timeout=3) as response:
                        if json.load(response).get("status") == "UP":
                            break
                except (OSError, ValueError):
                    pass
                if time.monotonic() > deadline or (run / "STOP").exists():
                    raise RuntimeError("Services did not become ready in time or stop requested")
                time.sleep(2)
        collector = launch("collector", [ROOT / "detection-platform/log_collector.py", "--log-dir", run / "logs",
                                          "--db", run / "logs.sqlite", "--follow", "--interval", "5"])
        time.sleep(6)
        capture = launch("capture", [ROOT / "detection-platform/feature_capture.py", "--run-id", run.name,
            "--prometheus", f"http://127.0.0.1:{info['prometheusPort']}", "--log-db", run / "logs.sqlite",
            "--output", run / "frames.jsonl", "--stop-file", run / "capture.stop"])
        driver = launch("workload", [ROOT / "scripts/capture-six-service-day.py", "--env-file", info["envFile"],
            "--run-dir", run, "--first-port", info["firstPort"], "--payment-url",
            f"http://127.0.0.1:{info['firstPort'] + 5}", "--phase-scale", scale, "--stop-file", run / "STOP"])
        state.update(state="COLLECTING", pids={"collector": collector.pid, "capture": capture.pid, "workload": driver.pid})
        atomic(run / "run-state.json", state)
        while driver.poll() is None:
            if collector.poll() is not None or capture.poll() is not None:
                (run / "STOP").touch()
                raise RuntimeError("A telemetry collector stopped; preserving partial evidence")
            time.sleep(2)
        state["workloadExitCode"] = driver.returncode
        progress = json.loads((run / "progress.json").read_bytes()) if (run / "progress.json").exists() else {}
        if driver.returncode not in (0, 1) or progress.get("state") != "LOAD_COMPLETE":
            raise RuntimeError("Workload failed or was stopped; partial evidence retained")
        state["state"] = "MATURING"
        atomic(run / "run-state.json", state)
        # The evidence clock ends with the driver; maturity does not manufacture more traffic.
        (run / "capture.stop").touch()
        capture.wait(timeout=90)
        time.sleep(6)
        collector.terminate()
        collector.wait(timeout=20)
        from log_collector import collect_once
        collect_once(run / "logs", run / "logs.sqlite")
        compose(info, "stop", "--timeout", "25")
        labels = json.loads((run / "labels.json").read_bytes())
        while time.time() < unix(labels["endUtc"]) + MATURITY:
            time.sleep(min(5, unix(labels["endUtc"]) + MATURITY - time.time()))
        finalize(run)
        from six_service_update import run_update
        summary = run_update(run / "split-plan.json", {run.name: run / "sealed"}, run / "daily-update")
        atomic(run / "daily-result.json", summary)
        state["state"] = "SEALED"
        return summary
    except BaseException as exc:
        state.update(state="INTERRUPTED" if isinstance(exc, KeyboardInterrupt) else "FAILED", errorType=type(exc).__name__)
        (run / "STOP").touch()
        raise
    finally:
        (run / "capture.stop").touch()
        for proc in reversed(children):
            if proc.poll() is None:
                # Allow the workload to finish its current bounded read and checkpoint.
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=20)
        for stream in streams:
            stream.close()
        try:
            compose(info, "stop", "--timeout", "25")
            state["containersStopped"] = not bool(compose(info, "ps", "--status", "running", "-q"))
        finally:
            state["finishedUtc"] = utc(time.time())
            atomic(run / "run-state.json", state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "status", "stop", "finalize"))
    parser.add_argument("--run-dir", required=True, type=local_directory)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".local/observability-compose/config.env")
    parser.add_argument("--image-prefix", default="phase33-20261129t110429z")
    parser.add_argument("--first-port", type=int, default=36801)
    parser.add_argument("--prometheus-port", type=int, default=36890)
    parser.add_argument("--jaeger-port", type=int, default=36886)
    parser.add_argument("--phase-scale", type=float, default=1)
    args = parser.parse_args()
    if not math.isfinite(args.phase_scale) or not 0 < args.phase_scale <= 1:
        parser.error("phase-scale must be in (0,1]; values below 1 are smoke checks, never publication evidence")
    run = args.run_dir
    if args.action == "prepare":
        result = prepare(run, args.env_file, args.image_prefix, args.first_port, args.prometheus_port, args.jaeger_port)
    elif args.action == "run":
        result = run_capture(run, args.phase_scale)
    elif args.action == "stop":
        load_runtime(run)
        (run / "STOP").touch()
        result = {"stopRequested": True, "note": "Supervisor will checkpoint, stop its own processes and preserve volumes"}
    elif args.action == "finalize":
        result = finalize(run)
    else:
        result = {p.stem: json.loads(p.read_bytes()) for p in [run / "run-state.json", run / "progress.json", run / "capture-summary.json",
                  run / "daily-result.json"] if p.exists()}
        result.update(prepared=(run / "runtime.json").exists(), started=(run / "run-state.json").exists(),
                      planned=(run / "protocol.json").exists())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
