"""Check batch-level alert and platform-fault output across successive queries."""
import availability_monitor as monitor
from availability_rule import AvailabilityConfig
from availability_source import PrometheusQueryError, ScrapeSample
from metrics_snapshot import SERVICES


def test_one_open_and_recovery_from_fresh_product_scrapes(monkeypatch):
    def fetch(url, at):
        samples = {service: ScrapeSample(1, at) for service in SERVICES}
        samples["product-service"] = ScrapeSample(int(at >= 60), at)
        samples["cart-service"] = ScrapeSample(None, None, "TARGET_MISSING")
        return samples

    monkeypatch.setattr(monitor, "fetch_availability", fetch)
    states, events = {}, []
    for at in range(0, 106, 15):
        states, report = monitor.poll_availability(states, "http://localhost", at, AvailabilityConfig())
        assert report["platform_fault"] is None
        rows = {row["service.name"]: row for row in report["services"]}
        assert rows["payment-service"]["state"] == "NORMAL"
        assert rows["cart-service"]["eligible_score"] is None
        assert rows["cart-service"]["quality_reason"] == "TARGET_MISSING"
        if at < 30:
            assert rows["product-service"]["raw_score"] == 1
            assert rows["product-service"]["eligible_score"] == 0
        events.extend(report["events"])
    assert [(event["service.name"], event["type"], event["transition"], event["condition_since"],
             event["source_time"], event["score"]) for event in events] == [
        ("product-service", "TARGET_SCRAPE_FAILED", "OPENED", 0, 30, 1),
        ("product-service", "TARGET_SCRAPE_FAILED", "RECOVERED", 60, 90, 0),
    ]


def test_failed_query_emits_one_platform_fault_and_breaks_both_timers(monkeypatch):
    def fetch(url, at):
        if at == 60:
            raise PrometheusQueryError("TRANSPORT_ERROR")
        samples = {service: ScrapeSample(1, at) for service in SERVICES}
        samples["order-service"] = ScrapeSample(int(at >= 45), at)
        samples["product-service"] = ScrapeSample(int(at < 45), at)
        return samples

    monkeypatch.setattr(monitor, "fetch_availability", fetch)
    states = {}
    events = []
    for at in range(0, 106, 15):
        states, report = monitor.poll_availability(states, "http://localhost", at, AvailabilityConfig())
        events.extend((event["service.name"], event["transition"], at) for event in report["events"])
        if at == 60:
            assert report["platform_fault"] == {"scope": "platform", "type": "COLLECTOR_QUERY_FAILED",
                                                "reason": "TRANSPORT_ERROR"}
            assert report["services"] == report["events"] == []
            assert states["order-service"].phase == "FIRING"
            assert states["product-service"].phase == "NORMAL"
    assert events == [("order-service", "OPENED", 30), ("product-service", "OPENED", 105),
                      ("order-service", "RECOVERED", 105)]
