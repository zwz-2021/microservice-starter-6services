"""Read the six targets' raw Prometheus up samples together with their scrape times."""
from dataclasses import dataclass
from http.client import HTTPException
import json
import math
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from metrics_snapshot import SERVICES


_UP = 'up{job="business"}'
# The HTTP vector timestamp is the evaluation time. timestamp() applied directly
# to the selector returns the source sample's time. Query both fields atomically.
AVAILABILITY_QUERY = (
    f'label_replace({_UP}, "availability_field", "up", "job", "business") or '
    f'label_replace(timestamp({_UP}), "availability_field", "scraped_at", "job", "business")'
)


class PrometheusQueryError(Exception):
    """The round failed before trustworthy per-target results were available."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ScrapeSample:
    up: int | None
    source_time: float | None
    reason: str | None = None


def _target_sample(rows, evaluated_at):
    if not rows:
        return ScrapeSample(None, None, "TARGET_MISSING")

    fields = {}
    target = None
    for labels, pair in rows:
        field = labels.get("availability_field")
        identity = {k: v for k, v in labels.items() if k not in ("availability_field", "__name__")}
        if (field not in ("up", "scraped_at") or not identity.get("instance")
                or labels.get("__name__") not in (None, "up")):
            return ScrapeSample(None, None, "INVALID_VALUE")
        if field in fields or (target is not None and target != identity):
            return ScrapeSample(None, None, "AMBIGUOUS_TARGET")
        target = identity
        if not isinstance(pair, list) or len(pair) != 2:
            return ScrapeSample(None, None, "INVALID_VALUE")
        evaluation_time, encoded = pair
        # Prometheus resolves query timestamps to milliseconds.
        if (type(evaluation_time) not in (int, float)
                or not evaluated_at - 0.001 <= evaluation_time <= evaluated_at + 0.001
                or not isinstance(encoded, str)):
            return ScrapeSample(None, None, "INVALID_VALUE")
        try:
            value = float(encoded)
        except ValueError:
            return ScrapeSample(None, None, "INVALID_VALUE")
        if not math.isfinite(value):
            return ScrapeSample(None, None, "INVALID_VALUE")
        fields[field] = value
    if fields.get("up") not in (0, 1) or "scraped_at" not in fields:
        return ScrapeSample(None, None, "INVALID_VALUE")
    return ScrapeSample(int(fields["up"]), fields["scraped_at"])


def _service_samples(payload, evaluated_at):
    if not isinstance(payload, dict):
        raise PrometheusQueryError("INVALID_RESPONSE")
    if payload.get("status") == "error":
        raise PrometheusQueryError("API_ERROR")
    if payload.get("warnings"):
        raise PrometheusQueryError("PARTIAL_RESPONSE")
    data = payload.get("data")
    if (payload.get("status") != "success" or not isinstance(data, dict) or data.get("resultType") != "vector"
            or not isinstance(data.get("result"), list)):
        raise PrometheusQueryError("INVALID_RESPONSE")
    grouped = {service: [] for service in SERVICES}
    for row in data["result"]:
        labels = row.get("metric") if isinstance(row, dict) else None
        if (not isinstance(labels, dict) or not all(isinstance(value, str) for value in labels.values())
                or labels.get("job") != "business" or not labels.get("service_name")):
            raise PrometheusQueryError("INVALID_RESPONSE")
        service = labels["service_name"]
        if service in grouped:
            grouped[service].append((labels, row.get("value")))
    return {service: _target_sample(rows, evaluated_at) for service, rows in grouped.items()}


def fetch_availability(prometheus_url, evaluated_at):
    """Return one ScrapeSample per service at the supplied Unix evaluation time."""
    if type(evaluated_at) not in (int, float) or not math.isfinite(evaluated_at):
        raise ValueError("Evaluation time must be finite Unix seconds")
    params = urlencode({"query": AVAILABILITY_QUERY, "time": evaluated_at})
    url = prometheus_url.rstrip("/") + "/api/v1/query?" + params
    try:
        with urlopen(url, timeout=8) as response:
            payload = json.load(response)
    except HTTPError as exc:
        exc.close()
        raise PrometheusQueryError("HTTP_ERROR") from None
    except (OSError, HTTPException):
        raise PrometheusQueryError("TRANSPORT_ERROR") from None
    except (ValueError, RecursionError):
        raise PrometheusQueryError("INVALID_RESPONSE") from None
    return _service_samples(payload, evaluated_at)
