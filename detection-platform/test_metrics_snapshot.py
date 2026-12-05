import pytest

from metrics_snapshot import service_records


def sample(rule, value, service="cart-service"):
    return {"metric": {"service_name": service, "__name__": "business:" + rule}, "value": [0, value]}


def test_idle_stopped_and_unobserved_have_distinct_values():
    values = service_records([sample("up", "1"), sample("qps", "0"), sample("latency_p95_seconds", "NaN"),
                              sample("up", "0", "order-service"), sample("qps", "3", "order-service")])
    records = {row["service.name"]: row for row in values}
    assert len(records) == 6
    cart = records["cart-service"]
    assert cart["request_rate"] == 0 and not cart["is_missing"]["request_rate"]
    assert cart["p95_latency_seconds"] is None and cart["is_missing"]["p95_latency_seconds"]
    order = records["order-service"]
    assert order["availability"] == 0 and not order["is_missing"]["availability"]
    assert order["request_rate"] is None and order["is_missing"]["request_rate"]
    assert records["payment-service"]["is_missing"]["availability"]


def test_duplicate_series_cannot_silently_overwrite_a_service_value():
    with pytest.raises(ValueError, match="Multiple samples for cart-service/availability"):
        service_records([sample("up", "1"), sample("up", "0")])
