"""Safety, real-HTTP response handling and checkpoint tests for one-day capture."""
from io import StringIO
import json
from pathlib import Path
import runpy
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest


D = runpy.run_path(str(Path(__file__).with_name("capture-six-service-day.py")))
GLOBALS = D["main"].__globals__


def test_daily_plan_is_eighteen_hours_and_roles_are_frozen():
    plan = D["make_plan"]()
    assert sum(s["durationSeconds"] for s in plan["steps"]) == 18 * 3600
    assert {r: sum(s["durationSeconds"] for s in plan["steps"] if s["role"] == r)
            for r in plan["roleOrder"]} == {
                "fit": 34200, "calibration": 14400, "release_validation": 14400, "test": 1800}
    for role in plan["roleOrder"]:
        assert [s["targetRequestsPerSecondPerService"] for s in plan["steps"] if s["role"] == role] == [.75, 1.5, 3]
        assert [s["load"] for s in plan["steps"] if s["role"] == role] == ["low", "medium", "high"]
    assert D["make_plan"](.005)["qualification"] == "smoke-only"


@pytest.mark.parametrize("scale", [0, -1, 2, float("nan"), float("inf")])
def test_invalid_scale_rejected(scale):
    with pytest.raises(ValueError):
        D["make_plan"](scale)


@pytest.mark.parametrize("url", ["http://example.com:8086", "http://127.0.0.1:8086@evil.example",
                                "http://127.0.0.1:8086/private", "http://127.0.0.1:8086?secret=x"])
def test_nonlocal_or_ambiguous_endpoint_rejected(url):
    with pytest.raises(D["DEMO"]["PopulateError"]):
        D["LocalClient"]({s: url for s in D["SERVICES"]})


def test_internal_credential_cannot_reach_another_service_or_payment_write():
    client = D["LocalClient"]({s: "http://127.0.0.1:9" for s in D["SERVICES"]})
    with pytest.raises(D["DriverError"], match="INVALID_INTERNAL_CREDENTIAL_TARGET"):
        client.call("user", "GET", "/api/users/me", internal="private")
    with pytest.raises(D["DriverError"], match="INVALID_REQUEST_SCOPE"):
        client.call("payment", "POST", "/internal/payments", {}, internal="private")


def test_real_http_accepts_async_orders_and_journal_never_stores_secrets():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            seen.append((self.headers["Authorization"], self.headers["X-Request-Id"]))
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            payload = json.dumps({"status": "CREATING", "id": "fixture", "secret": "body-secret"}).encode()
            self.send_response(202)
            self.send_header("X-Request-Id", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        journal = StringIO()
        client = D["LocalClient"]({s: f"http://127.0.0.1:{server.server_port}" for s in D["SERVICES"]}, journal)
        status, response = client.call("order", "POST", "/api/orders", {"password": "input-secret"}, token="token-secret")
        assert status == 202 and response["status"] == "CREATING"
        row = json.loads(journal.getvalue())
        assert row["status"] == 202 and row["sentRequestId"] == seen[0][1]
        assert row["requestId"] == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        assert seen[0][0] == "Bearer token-secret"
        assert all(secret not in journal.getvalue() for secret in ("body-secret", "input-secret", "token-secret"))
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_identity_refreshes_before_expiry_and_is_shared_safely():
    calls = []
    clock = [0]

    class Client:
        def call(self, *args, **kwargs):
            calls.append(args)
            return 200, {"accessToken": "token" + str(len(calls)), "tokenType": "Bearer", "expiresIn": 900}

    identity = D["Identity"](Client(), "fixture", "private", clock=lambda: clock[0])
    assert identity.token() == "token1"
    clock[0] = 779
    assert identity.token() == "token1"
    clock[0] = 780
    results = []
    workers = [threading.Thread(target=lambda: results.append(identity.token())) for _ in range(6)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert results == ["token2"] * 6 and len(calls) == 2


def test_six_independent_workers_report_payment_failures_without_hiding_counts():
    class Client:
        def call(self, service, *args, **kwargs):
            if service == "payment":
                raise D["DriverError"]("HTTP_ERROR", 503)
            return 200, {}

    class Identity:
        def token(self):
            return "unused"

    result = D["drive_chunk"](Client(), Identity(), {s: "/api/read" for s in D["SERVICES"]},
                               "private", .08, 100, lambda: False)
    assert all(n > 0 for n in result["requestsByService"].values())
    assert result["successesByService"]["payment-service"] == 0
    assert result["requests"] > result["successes"] > 0
    assert result["statusCountsByService"]["payment-service"]["HTTP_503"] > 0


def test_checkpoint_retains_only_finished_chunks_and_role_order(tmp_path):
    plan = D["make_plan"](.001)
    plan["checkpointSeconds"] = 1
    (tmp_path / "protocol.json").write_text(json.dumps(plan))
    stopped = [False]
    calls = []

    def drive(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            stopped[0] = True
        return {"requests": 6, "successes": 5 if len(calls) == 1 else 6,
                "requestsByService": {s + "-service": 1 for s in D["SERVICES"]},
                "successesByService": {s + "-service": int(s != "payment" or len(calls) != 1) for s in D["SERVICES"]},
                "statusCountsByService": {}}

    with patch.dict(GLOBALS, {"drive_chunk": drive}):
        result = D["run_load"](None, None, None, None, plan, tmp_path, lambda: stopped[0])
    labels = json.loads((tmp_path / "labels.json").read_bytes())
    progress = json.loads((tmp_path / "progress.json").read_bytes())
    assert result == 2 and len(labels["loads"]) == 2
    assert labels["loads"][0]["successes"] == 5
    assert labels["loads"][1]["successes"] == 6
    assert labels["loads"][0]["endUtc"] == labels["loads"][1]["startUtc"]
    assert labels["endUtc"] == labels["loads"][-1]["endUtc"]
    assert "reviewedUtc" not in labels and len(labels["protocolSha256"]) == 64
    assert progress["state"] == "STOPPED" and progress["failedChunks"] == 1


def test_existing_plan_can_be_used_but_started_run_cannot_be_overwritten(tmp_path, monkeypatch):
    # Local-only path guard is covered independently by existing demo tests.
    monkeypatch.setattr(D["DEMO"]["reset"], "ignored_local_path", lambda path: path)
    args = ["--run-dir", str(tmp_path), "--phase-scale", ".005", "--plan-only"]
    assert D["main"](args) == 0
    before = (tmp_path / "protocol.json").read_bytes()
    assert D["main"](args) == 0
    assert (tmp_path / "protocol.json").read_bytes() == before
    (tmp_path / "requests.jsonl").write_text("retained")
    assert D["main"](args[:-1] + ["--env-file", "unused"]) == 1
    assert (tmp_path / "requests.jsonl").read_text() == "retained"
