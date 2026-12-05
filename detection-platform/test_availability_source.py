"""Contract tests for the Prometheus availability query and its failure boundaries."""
from io import BytesIO
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

import availability_source as source
from metrics_snapshot import SERVICES


def row(field, value, service="cart-service", instance="cart-service:8084", evaluation_time=22):
    labels = {"job": "business", "instance": instance, "service_name": service, "availability_field": field}
    if field == "up":
        labels["__name__"] = "up"
    return {"metric": labels, "value": [evaluation_time, value]}


def vector(*rows):
    return {"status": "success", "data": {"resultType": "vector", "result": list(rows)}}


def reply(monkeypatch, body):
    calls = []
    def open_response(url, timeout):
        calls.append((url, timeout))
        return BytesIO(body)
    monkeypatch.setattr(source, "urlopen", open_response)
    return calls


def test_single_query_pairs_scrape_value_with_its_actual_time(monkeypatch):
    payload = vector(
        row("up", "0"), row("scraped_at", "17.123", "order-service", "order-service:8085"),
        row("scraped_at", "15.006"), row("up", "1", "order-service", "order-service:8085"),
    )
    calls = reply(monkeypatch, json.dumps(payload).encode())
    samples = source.fetch_availability("http://127.0.0.1:9090/", 22)
    assert samples["cart-service"] == source.ScrapeSample(0, 15.006)
    assert samples["order-service"] == source.ScrapeSample(1, 17.123)
    assert set(samples) == set(SERVICES)
    assert samples["payment-service"] == source.ScrapeSample(None, None, "TARGET_MISSING")
    (target, timeout), = calls
    assert timeout < 15
    url = urlsplit(target)
    assert url.path == "/api/v1/query"
    params = parse_qs(url.query)
    assert params["time"] == ["22"]
    query, = params["query"]
    assert query.count('up{job="business"}') == 2
    assert 'timestamp(up{job="business"})' in query
    assert '"availability_field", "scraped_at"' in query and '"availability_field", "up"' in query


@pytest.mark.parametrize(("rows", "reason"), [
    ([row("up", "0")], "INVALID_VALUE"),
    ([row("up", "0"), row("up", "0"), row("scraped_at", "15")], "AMBIGUOUS_TARGET"),
    ([row("up", "0"), row("scraped_at", "15", instance="other:8084")], "AMBIGUOUS_TARGET"),
    ([row("up", "0"), row("scraped_at", "15"), row("up", "1", instance="other:8084"),
      row("scraped_at", "17", instance="other:8084")], "AMBIGUOUS_TARGET"),
    ([row("up", "NaN"), row("scraped_at", "15")], "INVALID_VALUE"),
    ([row("up", "2"), row("scraped_at", "15")], "INVALID_VALUE"),
    ([row("up", "0"), row("scraped_at", "+Inf")], "INVALID_VALUE"),
    ([row("up", "0"), row("scraped_at", "15", evaluation_time=7)], "INVALID_VALUE"),
])
def test_malformed_and_duplicate_series_do_not_advance_their_target(monkeypatch, rows, reason):
    payload = vector(*rows, row("up", "1", "user-service", "user:8081"),
                     row("scraped_at", "15.28", "user-service", "user:8081"))
    reply(monkeypatch, json.dumps(payload).encode())
    samples = source.fetch_availability("http://localhost", 22)
    assert samples["cart-service"] == source.ScrapeSample(None, None, reason)
    assert samples["user-service"] == source.ScrapeSample(1, 15.28)


@pytest.mark.parametrize(("body", "reason"), [
    (b"{broken", "INVALID_RESPONSE"),
    (json.dumps({"status": "error", "error": "private details"}).encode(), "API_ERROR"),
    (json.dumps(dict(vector(), warnings=["private details"])).encode(), "PARTIAL_RESPONSE"),
    (b'{"status":"success","data":{"resultType":"matrix","result":[]}}', "INVALID_RESPONSE"),
    (json.dumps(vector({"metric": {}, "value": [22, "1"]})).encode(), "INVALID_RESPONSE"),
])
def test_invalid_response_is_one_platform_failure(monkeypatch, body, reason):
    reply(monkeypatch, body)
    with pytest.raises(source.PrometheusQueryError) as failure:
        source.fetch_availability("http://localhost", 22)
    assert failure.value.code == str(failure.value) == reason


@pytest.mark.parametrize(("error", "reason"), [
    (URLError("private details"), "TRANSPORT_ERROR"),
    (HTTPError("http://private.example", 503, "private details", {}, BytesIO()), "HTTP_ERROR"),
])
def test_network_failures_do_not_turn_into_six_missing_targets(monkeypatch, error, reason):
    def fail(url, timeout):
        raise error
    monkeypatch.setattr(source, "urlopen", fail)
    with pytest.raises(source.PrometheusQueryError) as failure:
        source.fetch_availability("http://localhost", 22)
    assert failure.value.code == str(failure.value) == reason
