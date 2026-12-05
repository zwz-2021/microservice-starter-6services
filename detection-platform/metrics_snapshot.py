"""Read one six-service feature snapshot from the Phase 2 Prometheus rules."""
import argparse
from datetime import datetime, timezone
import json
import math
import time
from urllib.parse import urlencode
from urllib.request import urlopen


SERVICES = tuple(f"{name}-service" for name in ("user", "product", "inventory", "cart", "order", "payment"))
RULE_FIELDS = {
    "business:up": "availability",
    "business:qps": "request_rate",
    "business:errors_5xx_per_second": "errors_5xx_per_second",
    "business:error_ratio": "error_rate",
    "business:latency_mean_seconds": "avg_latency_seconds",
    "business:latency_p95_seconds": "p95_latency_seconds",
    "business:cpu_ratio": "cpu_usage",
    "business:jvm_heap_ratio": "jvm_memory_ratio",
}


def service_records(rows):
    samples = {service: {} for service in SERVICES}
    for row in rows:
        labels = row["metric"]
        service = labels.get("service_name")
        field = RULE_FIELDS.get(labels.get("__name__"))
        if service not in samples or field is None:
            continue
        if field in samples[service]:
            raise ValueError(f"Multiple samples for {service}/{field}")
        value = float(row["value"][1])
        samples[service][field] = value if math.isfinite(value) else None

    records = []
    for service, values in samples.items():
        up = values.get("availability")
        if up not in (None, 0, 1):
            raise ValueError(f"Invalid availability for {service}")
        record = {"service.name": service, "availability": up}
        for field in RULE_FIELDS.values():
            if field != "availability":
                record[field] = values.get(field) if up == 1 else None
        record["is_missing"] = {field: record[field] is None for field in RULE_FIELDS.values()}
        records.append(record)
    return records


def fetch_snapshot(prometheus_url, at=None):
    at = time.time() if at is None else at
    selector = '{__name__=~"' + "|".join(RULE_FIELDS) + '"}'
    url = prometheus_url.rstrip("/") + "/api/v1/query?" + urlencode({"query": selector, "time": at})
    with urlopen(url, timeout=8) as response:
        payload = json.load(response)
    if payload.get("status") != "success" or payload["data"]["resultType"] != "vector":
        raise ValueError("Prometheus instant query failed")
    return {"timeUtc": datetime.fromtimestamp(at, timezone.utc).isoformat(),
            "services": service_records(payload["data"]["result"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    args = parser.parse_args()
    print(json.dumps(fetch_snapshot(args.prometheus), indent=2, allow_nan=False))
