"""Check real scrapes and optional bounded DB errors on the dedicated local acceptance stack."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".local/observability-compose/config.env"
PROJECT = "phase2-obs-smoke"
SERVICES = ("user", "product", "inventory", "cart", "order", "payment")
NAMES = {s + "-service" for s in SERVICES}
COMPOSE = ["docker", "compose", "-p", PROJECT, "--env-file", str(ENV), "-f", str(ROOT / "compose.yaml")]


def command(*args, data=None):
    return subprocess.run(args, input=data, text=True, capture_output=True, check=True, timeout=15).stdout.strip()


def until(label, check, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(2)
    raise TimeoutError(label)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def exercise(inject):
    # All probes run inside the Order container over compose DNS. Payment and MySQL
    # do not require host port mappings, and Authorization values travel over stdin.
    host = os.environ.get("DOCKER_HOST") or command(
        "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not host.startswith(("npipe://", "unix://")):
        raise RuntimeError("This acceptance check requires a local Docker engine.")
    db_id = command(*COMPOSE, "ps", "-q", "mysql")
    info = json.loads(command("docker", "inspect", db_id))[0]
    labels = info["Config"]["Labels"]
    if (labels.get("com.docker.compose.project") != PROJECT or
            labels.get("com.docker.compose.service") != "mysql" or
            not any(m.get("Name") == PROJECT + "_mysql-data" and m["Destination"] == "/var/lib/mysql"
                    for m in info["Mounts"]) or not info["State"]["Running"] or info["State"]["Paused"]):
        raise RuntimeError("Expected a running, dedicated test MySQL volume and project.")
    caller = command(*COMPOSE, "ps", "-q", "order-service")
    env = dict(line.split("=", 1) for line in ENV.read_text(encoding="ascii").splitlines())

    def curl(url, options=()):
        config = ['url = ' + json.dumps(url), *options]
        return command("docker", "exec", "-i", caller, "curl", "--silent", "--show-error",
                       "--max-time", "9", "--config", "-", data="\n".join(config) + "\n")

    def query(expr):
        data = json.loads(curl("http://prometheus:9090/api/v1/query",
                               ["get", "data-urlencode = " + json.dumps("query=" + expr)]))
        return {v["metric"]["service_name"]: float(v["value"][1]) for v in data["data"]["result"]}

    def up():
        values = query('up{job="business"}')
        return values if set(values) == NAMES and all(v == 1 for v in values.values()) else None

    report = {"experiment": "compose-6-db-read-5xx-" + uuid.uuid4().hex[:8], "startUtc": utc(),
              "up": until("Six healthy scrape targets", up, 240)}
    body = json.dumps({"username": env["ADMIN_USERNAME"], "password": env["ADMIN_PASSWORD"]})
    token = json.loads(curl("http://user-service:8081/api/auth/login",
                            ['header = "Content-Type: application/json"', "data = " + json.dumps(body)]))["accessToken"]
    resource_id = str(uuid.uuid4())
    routes = ("/api/users/me", "/api/products", "/api/inventory/" + resource_id, "/api/cart",
              "/api/orders", "/internal/payments/by-order/" + resource_id)

    def probe(item):
        i, s = item
        auth = "X-Service-Token: " + env["ORDER_SERVICE_TOKEN"] if s == "payment" else "Authorization: Bearer " + token
        status = curl(f"http://{s}-service:{8081 + i}{routes[i]}", [
            "header = " + json.dumps(auth), 'output = "/dev/null"', 'write-out = "%{http_code}"'])
        return s + "-service", int(status)

    def reads():
        with ThreadPoolExecutor(max_workers=6) as pool:
            return dict(pool.map(probe, enumerate(SERVICES)))

    baseline = reads()
    if baseline != dict(zip([s + "-service" for s in SERVICES], (200, 200, 404, 200, 200, 404))):
        raise RuntimeError(f"Unexpected healthy read results: {baseline}")
    report["healthyHttp"] = baseline
    if not inject:
        return report

    # The independent watchdog survives an interrupted Python process. It can only
    # unpause this exact test container ID and exits after one attempt.
    watchdog = subprocess.Popen(
        [sys.executable, "-c", "import subprocess,sys,time;time.sleep(45);"
         "subprocess.run(['docker','unpause',sys.argv[1]],timeout=10)", db_id],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        command("docker", "pause", db_id)
        report["faultStartUtc"] = utc()
        report["faultHttp"] = [reads()]
        time.sleep(17)  # Wait for at least one 15 s scrape of the first 5xx counter sample.
        report["faultHttp"].append(reads())
    finally:
        if command("docker", "inspect", "--format", "{{.State.Paused}}", db_id) == "true":
            command("docker", "unpause", db_id)
        report["unpausedUtc"] = utc()
        watchdog.terminate()
        watchdog.wait(timeout=5)
    if any(not all(500 <= v < 600 for v in codes.values()) for codes in report["faultHttp"]):
        raise RuntimeError(f"Missing 5xx: {report['faultHttp']}")
    until("Healthy HTTP reads after recovery", lambda: reads() == baseline)
    report["recoveredUtc"] = utc()

    def positive_rates():
        values = query("business:errors_5xx_per_second")
        return values if set(values) == NAMES and all(v > 0 for v in values.values()) else None

    report["errors5xxPerSecond"] = until("Positive per-service error rates", positive_rates)
    report["recoveredUp"] = until("Scrapes after recovery", up)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause-test-db-only", action="store_true",
                        help="Pause the dedicated phase2-obs-smoke DB for two read batches, then recover.")
    print(json.dumps(exercise(parser.parse_args().pause_test_db_only), indent=2))
