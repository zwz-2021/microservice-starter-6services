"""Label one bounded Product pause and its recovery after a local Phase 3.3 normal load run."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "detection-platform"))
from availability_source import fetch_availability, PrometheusQueryError
from metrics_snapshot import SERVICES


PRODUCT = "product-service"
PAUSE_SECONDS = 55
# Independent of the runner process. Retry if the Docker daemon is momentarily unavailable.
GUARD = """import subprocess,sys,time
time.sleep(65)
for attempt in range(4):
    try:
        if subprocess.run(sys.argv[1:], timeout=8).returncode == 0:
            break
    except (OSError, subprocess.TimeoutExpired):
        pass
    time.sleep(2)
"""


def utc(seconds=None):
    return datetime.fromtimestamp(time.time() if seconds is None else seconds, timezone.utc).isoformat().replace("+00:00", "Z")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=8).stdout.strip()


def target(context, project, service, port):
    cmd = ("docker", "--context", context)
    container = command(*cmd, "ps", "--no-trunc", "-q", "--filter", "label=com.docker.compose.project=" + project,
                        "--filter", "label=com.docker.compose.service=" + service)
    require(re.fullmatch("[0-9a-f]{64}", container), f"Expected one running {service} container")
    require(command(*cmd, "inspect", "-f", "{{.State.Status}}", container) == "running", f"{service} is not running")
    ports = json.loads(command(*cmd, "inspect", "-f", "{{json .NetworkSettings.Ports}}", container))
    binds = ports.get(f"{port}/tcp") or []
    require(len(binds) == 1 and binds[0]["HostIp"] == "127.0.0.1", f"{service} must be published only on loopback")
    return container, "http://127.0.0.1:" + str(int(binds[0]["HostPort"]))


def product_read(url):
    with urlopen(url + "/api/products?size=1", timeout=4) as response:
        require(response.status == 200 and isinstance(json.load(response).get("items"), list), "Catalog read failed")
    return utc()


def write_report(path, report):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def verify_recovery(prometheus, product_url, resumed):
    deadline = time.monotonic() + 120
    read_at, successes = None, []
    while time.monotonic() < deadline:
        if read_at is None:
            try:
                read_at = product_read(product_url)
            except (OSError, ValueError):
                pass
        now = time.time()
        try:
            sample = fetch_availability(prometheus, now)[PRODUCT]
            stamp = sample.source_time
            if sample.up == 1 and stamp is not None and resumed <= stamp <= now and now - stamp <= 20:
                if successes and not 0 <= stamp - successes[-1] <= 20:
                    successes.clear()
                if not successes or stamp > successes[-1]:
                    successes.append(stamp)
            else:
                successes.clear()
        except PrometheusQueryError:
            successes.clear()
        if read_at and len(successes) >= 3 and successes[-1] - successes[0] >= 30:
            return {"catalogHttpStatus": 200, "catalogReadUtc": read_at, "healthyScrapeUtc": list(map(utc, successes)),
                    "healthySpanSeconds": successes[-1] - successes[0]}
        time.sleep(2)
    raise ValueError("Recovery evidence incomplete after 120 seconds")


def fault_scrapes(prometheus, start, end):
    query = urlencode({"query": 'up{job="business"}[3m]', "time": end})
    with urlopen(prometheus + "/api/v1/query?" + query, timeout=5) as response:
        payload = json.load(response)
    require(payload.get("status") == "success" and not payload.get("warnings")
            and payload["data"]["resultType"] == "matrix", "Could not verify outage scrape history")
    by_service = {}
    for series in payload["data"]["result"]:
        service = series["metric"]["service_name"]
        if service in SERVICES:
            require(service not in by_service, "Expected one target per service")
            by_service[service] = [{"timeUtc": utc(t), "up": int(v)} for t, v in series["values"] if start <= t <= end]
    return by_service


def docker_boundaries(cmd, ident, start, resumed):
    events = command(*cmd, "events", "--filter", "container=" + ident, "--filter", "event=pause",
                     "--filter", "event=unpause", "--since", str(int(start) - 2), "--until", str(int(resumed) + 2),
                     "--format", "{{.TimeNano}} {{.Action}}").splitlines()
    boundaries = [line.split() for line in events]
    require([action for _, action in boundaries] == ["pause", "unpause"], "Expected one Docker pause/unpause pair")
    return [int(stamp) / 1_000_000_000 for stamp, _ in boundaries]


def idle_load(start, end):
    return {"load": "idle", "startUtc": start, "endUtc": end, "targetRequestsPerSecond": 0,
            "requests": 0, "successes": 0, "requestsByService": dict.fromkeys(SERVICES, 0),
            "note": "Normal load driver stopped. Counts describe the driver only. Catalog verification requests are tracked separately."}


def experiment(project, context, ident, product_url, prometheus, path, normal_end):
    require(not path.exists(), "An outage report already exists for this run")
    baseline_read = product_read(product_url)
    now = time.time()
    baseline = fetch_availability(prometheus, now)[PRODUCT]
    require(baseline.up == 1 and 0 <= now - baseline.source_time <= 20, "Product has no fresh successful baseline scrape")
    name = project + "-product-pause"
    fault = {"experimentId": name, "services": [PRODUCT], "type": "container_pause", "durationSeconds": PAUSE_SECONDS,
             "baselineCatalogUtc": baseline_read, "baselineScrapeUtc": utc(baseline.source_time),
             "startUtc": None, "endUtc": None}
    report = {"runId": project, "faults": [fault], "recoveries": []}
    with path.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2)
    cmd = ("docker", "--context", context)
    guard = subprocess.Popen([sys._base_executable, "-c", GUARD, *cmd, "unpause", ident],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                             start_new_session=os.name != "nt")
    try:
        command(*cmd, "pause", ident)
        start = time.time()
        fault["startUtc"] = utc(start)
        write_report(path, report)
        print("Paused Product", fault["startUtc"], flush=True)
        time.sleep(PAUSE_SECONDS)
    finally:
        if command(*cmd, "inspect", "-f", "{{.State.Status}}", ident) == "paused":
            command(*cmd, "unpause", ident)
        resumed = time.time()
        require(command(*cmd, "inspect", "-f", "{{.State.Status}}", ident) == "running", "Product still needs recovery")
        guard.terminate()
        guard.wait(timeout=5)
        if fault["startUtc"] is not None:
            fault["endUtc"] = utc(resumed)
            recovery = {"experimentId": name, "services": [PRODUCT], "startUtc": utc(resumed), "endUtc": None}
            report["recoveries"].append(recovery)
            write_report(path, report)
    start, resumed = docker_boundaries(cmd, ident, start, resumed)
    fault.update(startUtc=utc(start), endUtc=utc(resumed), boundarySource="docker_events")
    recovery["startUtc"] = utc(resumed)
    write_report(path, report)
    print("Resumed Product", recovery["startUtc"], flush=True)
    recovery.update(verify_recovery(prometheus, product_url, resumed))
    recovery["endUtc"] = utc()
    report["loads"] = [idle_load(normal_end, recovery["endUtc"])]
    write_report(path, report)
    fault["scrapes"] = fault_scrapes(prometheus, start, resumed)
    write_report(path, report)
    require(any(s["up"] == 0 for s in fault["scrapes"].get(PRODUCT, [])), "No failed Product scrape observed")
    print("Confirmed recovery", recovery["endUtc"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--pause-product", action="store_true", help="explicitly enable the 55-second pause")
    args = parser.parse_args()
    project = args.run_dir.resolve().name
    require(re.fullmatch(r"phase33-[0-9]{8}t[0-9]{6}z", project), "Expected a Phase 3.3 experiment project")
    labels = json.loads((args.run_dir / "labels.json").read_text(encoding="utf-8"))
    require(labels["runId"] == project and PRODUCT in labels["services"], "Run and target do not match labels")
    context = command("docker", "context", "show")
    endpoint = command("docker", "context", "inspect", context, "-f", "{{.Endpoints.docker.Host}}")
    require(endpoint.startswith(("unix:///", "npipe:////./pipe/")), "Docker context must use a local socket")
    ident, product_url = target(context, project, PRODUCT, 8082)
    _, prometheus = target(context, project, "prometheus", 9090)
    print(f"Verified {project}, Product {product_url}, Prometheus {prometheus}", flush=True)
    if not args.pause_product:
        print("Read-only check complete")
        return
    loads = labels["loads"]
    require([p["load"] for p in loads] == ["low", "medium", "high"] and all(p.get("endUtc") for p in loads)
            and labels.get("endUtc") == loads[-1]["endUtc"]
            and datetime.fromisoformat(labels["endUtc"]) <= datetime.now(timezone.utc),
            "Wait for the three normal load intervals to finish")
    experiment(project, context, ident, product_url, prometheus, args.run_dir / "outage.json", labels["endUtc"])


if __name__ == "__main__":
    main()
