"""Bounded local six-service read workload with a preregistered one-day split.

A real login/cart/order/payment transaction creates the fixtures first. Payment
reads use the existing Order service credential, on an explicitly supplied
loopback endpoint. They are labelled internal payment queries, not checkouts.
This program drives HTTP and labels only; a separate runner collects telemetry.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import hashlib
import math
from pathlib import Path
import re
import runpy
import secrets
import threading
import time
import urllib.error
import urllib.request
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
DEMO = runpy.run_path(str(ROOT / "scripts/populate-local-demo.py"))
SERVICES = ("user", "product", "inventory", "cart", "order", "payment")
RATES = (0.75, 1.5, 3.0)
LOAD_NAMES = ("low", "medium", "high")
ROLE_SECONDS = (("fit", 34200), ("calibration", 14400),
                ("release_validation", 14400), ("test", 1800))


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def make_plan(scale=1.0):
    if not math.isfinite(scale) or not 0 < scale <= 1:
        raise ValueError("phase scale must be finite and in (0,1]")
    return {"schemaVersion": 1, "services": [s + "-service" for s in SERVICES],
            "workload": "five-public-reads-and-order-authenticated-payment-read",
            "qualification": "daily-candidate" if scale == 1 else "smoke-only",
            "roleOrder": [r for r, _ in ROLE_SECONDS], "phaseScale": scale,
            "checkpointSeconds": 60,
            "steps": [{"role": role, "load": name,
                       "targetRequestsPerSecondPerService": rate,
                       "durationSeconds": total / len(RATES) * scale}
                      for role, total in ROLE_SECONDS for name, rate in zip(LOAD_NAMES, RATES)]}


class DriverError(Exception):
    """Only static codes, never URLs, bodies or credentials, enter diagnostics."""
    def __init__(self, code, status=None):
        super().__init__(code)
        self.code, self.status = code, status


class LocalClient:
    def __init__(self, bases, journal=None):
        self.bases = {s: DEMO["loopback_base"](base) for s, base in bases.items()}
        if set(self.bases) != set(SERVICES):
            raise DriverError("EXPECTED_SIX_ENDPOINTS")
        self.journal = journal
        self.lock = threading.Lock()
        self.local = threading.local()

    def call(self, service, method, path, body=None, *, token=None, key=None, internal=None):
        if service == "payment":
            if not (method == "GET" and internal
                    and re.fullmatch(r"/internal/payments/by-order/[0-9a-f-]{36}", path)):
                raise DriverError("INVALID_REQUEST_SCOPE")
        elif service not in self.bases or not path.startswith("/api/"):
            raise DriverError("INVALID_REQUEST_SCOPE")
        if internal is not None and service != "payment":
            raise DriverError("INVALID_INTERNAL_CREDENTIAL_TARGET")
        request_id = str(uuid4())
        headers = {"Accept": "application/json", "X-Request-Id": request_id}
        if token:
            headers["Authorization"] = "Bearer " + token
        if internal:
            headers["X-Service-Token"] = internal
        if key:
            headers["Idempotency-Key"] = key
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.bases[service] + path, method=method, headers=headers,
                                         data=None if body is None else json.dumps(body).encode())
        if not hasattr(self.local, "opener"):
            self.local.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), DEMO["NoRedirect"]())
        status, code, begin, returned_id = None, None, utc(), None
        try:
            try:
                response = self.local.opener.open(request, timeout=10)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                status = response.status
                response_id = response.headers.get("X-Request-Id", "")
                if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", response_id):
                    returned_id = response_id
                raw = response.read(1_048_577)
            if len(raw) > 1_048_576:
                raise DriverError("RESPONSE_TOO_LARGE", status)
            try:
                result = json.loads(raw)
            except (ValueError, UnicodeError):
                raise DriverError("INVALID_RESPONSE", status) from None
            if status not in (200, 201, 202) or not isinstance(result, dict):
                raise DriverError("HTTP_ERROR", status)
            return status, result
        except DriverError as error:
            code = error.code
            raise
        except (urllib.error.URLError, OSError, TimeoutError):
            code = "NETWORK_OUTCOME_UNKNOWN"
            raise DriverError(code) from None
        finally:
            if self.journal:
                record = {"service": service + "-service", "sentRequestId": request_id,
                          "requestId": returned_id,
                          "method": method, "startUtc": begin, "endUtc": utc(),
                          "status": status, "error": code}
                with self.lock:
                    self.journal.write(json.dumps(record, separators=(",", ":")) + "\n")
                    self.journal.flush()


class Identity:
    def __init__(self, client, username, password, clock=time.monotonic):
        self.client, self.username, self.password, self.clock = client, username, password, clock
        self.value, self.refresh_at = None, 0
        self.lock = threading.Lock()

    def token(self):
        with self.lock:
            if self.value is None or self.clock() >= self.refresh_at:
                started = self.clock()
                _, result = self.client.call("user", "POST", "/api/auth/login",
                                             {"username": self.username, "password": self.password})
                ttl = result.get("expiresIn")
                if (not isinstance(result.get("accessToken"), str) or not result["accessToken"]
                        or result.get("tokenType") != "Bearer" or type(ttl) is not int or ttl < 60):
                    raise DriverError("INVALID_LOGIN_RESPONSE")
                self.value = result["accessToken"]
                self.refresh_at = started + ttl - min(120, ttl / 3)
            return self.value


def wait_order(client, identity, order_id, allowed, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, order = client.call("order", "GET", "/api/orders/" + order_id, token=identity.token())
        if order.get("status") in allowed:
            return order
        if order.get("status") in ("PAID", "CANCELLED", "EXPIRED", "PAYMENT_FAILED", "CREATE_FAILED"):
            raise DriverError("FIXTURE_ORDER_UNEXPECTED_TERMINAL")
        time.sleep(0.5)
    raise DriverError("FIXTURE_ORDER_TIMEOUT")


def prepare(client, credentials, output):
    if any(not credentials.get(name) for name in ("ADMIN_USERNAME", "ADMIN_PASSWORD", "ORDER_SERVICE_TOKEN")):
        raise DriverError("MISSING_PRIVATE_ENV_FIELD")
    admin = Identity(client, credentials["ADMIN_USERNAME"], credentials["ADMIN_PASSWORD"])
    identity = Identity(client, "day_" + uuid4().hex[:18], secrets.token_urlsafe(24))
    # Writes are single attempts with unique stable keys. On ambiguous failure
    # stop; do not generate a second key or reset any persistent database.
    client.call("user", "POST", "/api/users/register",
                {"username": identity.username, "password": identity.password})
    identity.token()
    _, product = client.call("product", "POST", "/api/admin/products",
                            {"name": "single-day-" + uuid4().hex[:12], "description": "Normal read fixture",
                             "unitPrice": "6.00", "currency": "CNY", "status": "ON_SALE"},
                            token=admin.token(), key=str(uuid4()))
    product_id = product["id"]
    client.call("inventory", "PUT", f"/api/admin/inventory/{product_id}/stock",
                {"initialQty": 5}, token=admin.token(), key=str(uuid4()))
    _, cart = client.call("cart", "GET", "/api/cart", token=identity.token())
    _, cart = client.call("cart", "POST", "/api/cart/items",
                         {"productId": product_id, "quantity": 1, "expectedVersion": cart["version"]},
                         token=identity.token(), key=str(uuid4()))
    _, order = client.call("order", "POST", "/api/orders", {"cartVersion": cart["version"]},
                          token=identity.token(), key=str(uuid4()))
    order_id = order.get("id") or order.get("details", {}).get("orderId")
    if not isinstance(order_id, str):
        raise DriverError("FIXTURE_ORDER_ID_MISSING")
    wait_order(client, identity, order_id, {"PENDING_PAYMENT"})
    client.call("order", "POST", f"/api/orders/{order_id}/pay", {},
                token=identity.token(), key=str(uuid4()))
    order = wait_order(client, identity, order_id, {"PAID"})
    payment_route = "/internal/payments/by-order/" + order_id
    _, payment = client.call("payment", "GET", payment_route, internal=credentials["ORDER_SERVICE_TOKEN"])
    if (payment.get("status") != "SUCCESS" or payment.get("orderId") != order_id
            or payment.get("id") != order.get("paymentId")):
        raise DriverError("FIXTURE_PAYMENT_MISMATCH")
    fixture = {"preparedUtc": utc(), "productId": product_id, "orderId": order_id,
               "paymentId": payment["id"], "orderStatus": "PAID", "paymentStatus": "SUCCESS",
               "paymentTraffic": "Order-authenticated internal GET of a real persisted payment",
               "routesByService": {"user-service": "/api/users/me", "product-service": "/api/products/{id}",
                                   "inventory-service": "/api/inventory/{productId}", "cart-service": "/api/cart",
                                   "order-service": "/api/orders/{id}",
                                   "payment-service": "/internal/payments/by-order/{orderId}"}}
    DEMO["atomic_json"](output / "fixture.json", fixture)
    reads = {"user": "/api/users/me", "product": "/api/products/" + product_id,
             "inventory": "/api/inventory/" + product_id, "cart": "/api/cart",
             "order": "/api/orders/" + order_id, "payment": payment_route}
    return identity, reads


def drive_chunk(client, identity, reads, credential, duration, rate, stop,
                clock=time.monotonic, sleeper=time.sleep):
    deadline = clock() + duration

    def worker(service):
        counts = Counter()
        next_request = clock()
        while clock() < deadline and not stop():
            sleeper(max(0, min(next_request, deadline) - clock()))
            if clock() >= deadline or stop():
                break
            counts["requests"] += 1
            try:
                auth = identity.token() if service in ("user", "cart", "order") else None
                status, result = client.call(service, "GET", reads[service], token=auth,
                                             internal=credential if service == "payment" else None)
                if status != 200 or (service == "payment" and result.get("status") != "SUCCESS"):
                    raise DriverError("READ_NOT_CONFIRMED", status)
                counts["successes"] += 1
                counts["HTTP_200"] += 1
            except DriverError as error:
                counts["HTTP_" + str(error.status) if error.status is not None else error.code] += 1
            next_request = max(next_request + 1 / rate, clock())
        return service, dict(counts)

    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="six-service-read") as pool:
        results = dict(pool.map(worker, SERVICES))
    return {"requests": sum(r.get("requests", 0) for r in results.values()),
            "successes": sum(r.get("successes", 0) for r in results.values()),
            "requestsByService": {s + "-service": r.get("requests", 0) for s, r in results.items()},
            "successesByService": {s + "-service": r.get("successes", 0) for s, r in results.items()},
            "statusCountsByService": {s + "-service": {k: v for k, v in r.items()
                                                       if k not in ("requests", "successes")}
                                      for s, r in results.items()}}


def run_load(client, identity, reads, credential, plan, run_dir, stop):
    begin = utc()
    labels = {"runId": run_dir.name, "services": plan["services"], "startUtc": begin,
              "endUtc": begin, "loads": [], "faults": [], "recoveries": [],
              "qualification": plan["qualification"], "workload": plan["workload"],
              "phaseScale": plan["phaseScale"],
              "protocolSha256": hashlib.sha256((run_dir / "protocol.json").read_bytes()).hexdigest()}
    DEMO["atomic_json"](run_dir / "labels.json", labels)
    interrupted, failed_chunks = False, 0
    for step_index, step in enumerate(plan["steps"]):
        remaining = step["durationSeconds"]
        while remaining > 1e-6 and not stop():
            duration = min(plan["checkpointSeconds"], remaining)
            # The next scheduled interval starts at the preceding checkpoint.
            # Checkpoint I/O consumes real interval time; it adds no requests.
            # Keeping adjacent annotation boundaries avoids artificial 1-ms
            # unlabelled gaps invalidating every 120-second window.
            start = labels["endUtc"]
            result = drive_chunk(client, identity, reads, credential, duration,
                                 step["targetRequestsPerSecondPerService"], stop)
            end = utc()
            if stop():
                interrupted = True
                break  # The journal retains requests from the unsealed tail.
            row = {**step, **result, "step": step_index, "startUtc": start, "endUtc": end}
            labels["loads"].append(row)
            labels["endUtc"] = end
            failed_chunks += int(result["successes"] != result["requests"])
            DEMO["atomic_json"](run_dir / "labels.json", labels)
            DEMO["atomic_json"](run_dir / "progress.json",
                                {"state": "RUNNING", "updatedUtc": end, "step": step_index,
                                 "role": step["role"], "completedChunks": len(labels["loads"]),
                                 "failedChunks": failed_chunks})
            print(f"{end} {step['role']} {step['load']} {result['successes']}/{result['requests']}", flush=True)
            remaining -= duration
        if interrupted or stop():
            interrupted = True
            break
    DEMO["atomic_json"](run_dir / "progress.json",
                        {"state": "STOPPED" if interrupted else "LOAD_COMPLETE", "updatedUtc": utc(),
                         "completedChunks": len(labels["loads"]), "failedChunks": failed_chunks,
                         "labelReviewRequired": True})
    return 2 if interrupted else int(failed_chunks > 0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--first-port", type=int, default=36801)
    parser.add_argument("--payment-url", default="http://127.0.0.1:36806")
    parser.add_argument("--phase-scale", type=float, default=1,
                        help="less than 1 is explicitly smoke-only; never satisfies daily gate by itself")
    parser.add_argument("--stop-file", type=Path)
    parser.add_argument("--plan-only", action="store_true", help="write frozen plan without contacting services")
    args = parser.parse_args(argv)
    try:
        plan = make_plan(args.phase_scale)
        output = DEMO["reset"].ignored_local_path(args.run_dir)
        if not 1 <= args.first_port <= 65531:
            raise DriverError("INVALID_FIRST_PORT")
        bases = {s: f"http://127.0.0.1:{args.first_port+i}" for i, s in enumerate(SERVICES[:-1])}
        bases["payment"] = args.payment_url
        client = LocalClient(bases)
        output.mkdir(parents=True, exist_ok=True)
        plan_path = output / "protocol.json"
        if plan_path.exists():
            if json.loads(plan_path.read_bytes()) != plan:
                raise DriverError("EXISTING_PROTOCOL_DIFFERS")
        else:
            with plan_path.open("x", encoding="utf-8") as file:
                json.dump(plan, file, indent=2)
                file.write("\n")
        if args.plan_only:
            print(json.dumps({"state": "PLANNED", "durationSeconds": sum(x["durationSeconds"] for x in plan["steps"]),
                              "qualification": plan["qualification"]}))
            return 0
        if args.env_file is None:
            raise DriverError("ENV_FILE_REQUIRED")
        if any((output / name).exists() for name in ("requests.jsonl", "labels.json", "fixture.json")):
            raise DriverError("RUN_ALREADY_STARTED_USE_NEW_DIRECTORY")
        stop_file = args.stop_file or output / "stop-requested"
        if stop_file.exists():
            raise DriverError("STOP_ALREADY_REQUESTED")
        credentials = DEMO["reset"].read_env(args.env_file)
        with (output / "requests.jsonl").open("x", encoding="utf-8", newline="\n") as journal:
            client.journal = journal
            identity, reads = prepare(client, credentials, output)
            return run_load(client, identity, reads, credentials["ORDER_SERVICE_TOKEN"], plan, output, stop_file.exists)
    except KeyboardInterrupt:
        print("INTERRUPTED: completed checkpoints and request journal retained", flush=True)
        return 2
    except (DriverError, DEMO["PopulateError"], DEMO["reset"].ResetError, OSError, ValueError, KeyError) as error:
        # Never stringify third-party errors: they can contain credentials or response bodies.
        print(error.code if isinstance(error, DriverError) else "CAPTURE_SETUP_OR_IO_FAILED", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
