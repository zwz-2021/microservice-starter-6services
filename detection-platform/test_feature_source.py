"""Sample-time alignment of Prometheus recording rules and their raw evidence."""
from io import BytesIO
import json
from urllib.parse import parse_qs, urlsplit

import pytest

import feature_source as source
from metrics_snapshot import RULE_FIELDS, SERVICES


CART, PAYMENT = "cart-service", "payment-service"
AT = 210.125
SCHEDULED = 221.2


def series(name, *samples, service=CART, **labels):
    return {"metric": {"__name__": name, "service_name": service, **labels},
            "values": [[at, str(value)] for at, value in samples]}


def target(name, *samples, instance="cart:8084", **labels):
    return series(name, *samples, instance=instance, job="business", **labels)


def serve(monkeypatch, *responses):
    calls = []
    def reply(url, timeout):
        assert 0 < timeout <= 12
        calls.append(parse_qs(urlsplit(url).query))
        data = responses[len(calls) - 1]
        if isinstance(data, list):
            data = {"status": "success", "data": {"resultType": "matrix", "result": data}}
        return BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(source, "urlopen", reply)
    return calls


def test_recording_sample_sets_t_and_original_scrapes_define_the_half_open_window(monkeypatch):
    before, inside = AT - 120, AT - 119.999
    rules = [
        series("business:up", (AT - 15, 1), (AT, 1)),
        series("business:qps", (AT, 0.0625)), series("business:errors_5xx_per_second", (AT, 0)),
        series("business:error_ratio", (AT, 0)),
        series("business:up", (AT, 1), service=PAYMENT),
    ]
    samples = [
        target("up", (before, 1), (inside, 1), (AT, 1)),
        target("http_server_requests_seconds_count", (inside, 2), (AT, 5), status="200"),
        target("http_server_requests_seconds_count", (AT, 1), status="202"),
        target("http_server_requests_seconds_sum", (AT, 0.009)),
        target("http_server_requests_seconds_bucket", (AT, 5), le="+Inf"),
        target("process_cpu_usage", (AT - 10, "NaN"), (AT, 0.2)),
        target("jvm_memory_max_bytes", (inside, -1), (AT, 100), area="heap"),
    ]
    calls = serve(monkeypatch, rules, samples)
    at, records = source.fetch_feature_round("http://localhost", SCHEDULED)
    assert at == AT and set(records) == set(SERVICES)
    assert [float(p["time"][0]) for p in calls] == [SCHEDULED, AT]
    assert calls[0]["query"][0].endswith("[45s]")
    query = calls[1]["query"][0]
    assert 'job="business"' in query and 'uri!~"/actuator(/.*)?"' in query
    assert query.endswith("[2m]") and 'le=~"|[+]Inf"' in query
    record = records[CART]
    for key in ("raw", "record_times", "missing_reasons"):
        assert set(record[key]) == {*RULE_FIELDS.values(), *source.COUNT_RATES}
    assert record["raw"]["request_count_estimate"] == 7.5
    assert record["raw"]["error_count_estimate"] == 0
    assert record["record_times"]["request_count_estimate"] == AT
    assert record["missing_reasons"]["error_count_estimate"] is None
    assert record["scrapes"] == [[inside, 1], [AT, 1]]
    assert record["source_times"] == {
        "http_count": [inside, AT], "http_5xx": [], "http_bucket": [AT], "http_sum": [AT],
        "cpu": [AT], "heap_max": [AT], "heap_used": [],
    }
    assert records[PAYMENT]["scrape_reason"] == "TARGET_MISSING"
    assert records[PAYMENT]["raw"]["error_count_estimate"] is None
    assert records[PAYMENT]["missing_reasons"]["error_count_estimate"] == "MISSING_SERIES"


def test_mismatched_rules_keep_the_original_while_duplicates_and_nonfinite_are_unusable(monkeypatch):
    rules = [
        series("business:up", (AT, 1)), series("business:qps", (AT - 15, 3)),
        series("business:cpu_ratio", (AT, 0.1)), series("business:cpu_ratio", (AT, 0.2)),
        series("business:latency_p95_seconds", (AT, "NaN")),
        series("business:error_ratio", (AT, 0.4), (AT + 2, 0.8)),
        series("business:up", (AT - 15, 0), service=PAYMENT),
    ]
    serve(monkeypatch, rules, [target("up", (AT, 1)), target("up", (AT, 0), instance="second:8084")])
    at, records = source.fetch_feature_round("http://localhost", SCHEDULED)
    assert at == AT
    sample = records[CART]
    assert sample["raw"]["request_count_estimate"] == 360
    assert sample["record_times"]["request_count_estimate"] == AT - 15
    assert sample["missing_reasons"]["request_count_estimate"] == "RECORD_TIME_MISMATCH"
    assert sample["raw"]["error_rate"] == 0.4 and sample["missing_reasons"]["error_rate"] is None
    assert sample["raw"]["cpu_usage"] is None and sample["missing_reasons"]["cpu_usage"] == "AMBIGUOUS_SERIES"
    assert sample["missing_reasons"]["p95_latency_seconds"] == "INVALID_VALUE"
    assert sample["scrape_reason"] == "AMBIGUOUS_TARGET" and not sample["scrapes"]
    assert records[PAYMENT]["missing_reasons"]["availability"] == "RECORD_TIME_MISMATCH"


def test_only_the_matched_targets_valid_scrapes_supply_family_evidence(monkeypatch):
    rules = [series("business:up", (AT, 1))]
    samples = [
        target("up", (AT - 15, 0), (AT, 1)),
        target("http_server_requests_seconds_count", (AT, 4), status="503"),
        target("http_server_requests_seconds_count", (AT - 15, 2), status="503", instance="second:8084"),
    ]
    serve(monkeypatch, rules, samples)
    _, records = source.fetch_feature_round("http://localhost", SCHEDULED)
    assert records[CART]["scrape_reason"] == "AMBIGUOUS_TARGET"
    assert records[CART]["source_times"]["http_5xx"] == [AT]
    assert records[CART]["scrapes"] == [[AT - 15, 0], [AT, 1]]


@pytest.mark.parametrize(("responses", "code"), [
    (([],), "NO_RECORDING_TIME"),
    (([series("business:up", (SCHEDULED - 45, 1))],), "NO_RECORDING_TIME"),
    (([series("business:qps", (AT, 2))],), "NO_RECORDING_TIME"),
    (({"status": "success", "data": {"resultType": "vector", "result": []}},), "INVALID_RESPONSE"),
    (([series("business:up", (AT, 1))], {"status": "error"}), "API_ERROR"),
    (([series("business:up", (AT, 1))], {"status": "success", "warnings": ["partial"]}), "PARTIAL_RESPONSE"),
    (([series("business:up", (AT, 1))], [target("up", (AT, 1), (AT - 1, 1))]), "INVALID_RESPONSE"),
])
def test_query_failures_have_stable_diagnostics_without_inventing_t(monkeypatch, responses, code):
    serve(monkeypatch, *responses)
    with pytest.raises(source.PrometheusQueryError) as failed:
        source.fetch_feature_round("http://localhost", SCHEDULED)
    assert failed.value.code == code
