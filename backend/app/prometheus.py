from __future__ import annotations

import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen


class PrometheusError(RuntimeError):
    """Raised when a Prometheus query cannot return a trustworthy value."""


class PrometheusClient:
    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Prometheus URL must be an absolute HTTP(S) URL")
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def query_scalar(
        self,
        rule_name: str,
        namespace: str,
        service: str,
    ) -> float | None:
        selector = (
            f'{rule_name}{{namespace={json.dumps(namespace)},'
            f'service={json.dumps(service)}}}'
        )
        url = f"{self.base_url}/api/v1/query?{urlencode({'query': selector})}"
        try:
            with urlopen(url, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            raise PrometheusError(f"Prometheus query failed: {error}") from error

        results = payload.get("data", {}).get("result", [])
        if payload.get("status") != "success":
            raise PrometheusError("Prometheus returned an unsuccessful response")
        if not results:
            return None
        if len(results) != 1:
            raise PrometheusError(f"{rule_name} returned multiple scoped series")

        metric = results[0].get("metric", {})
        if (
            metric.get("namespace") != namespace
            or metric.get("service") != service
        ):
            raise PrometheusError(f"{rule_name} returned a series outside its scope")
        try:
            value = float(results[0]["value"][1])
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise PrometheusError(f"{rule_name} returned a non-numeric value") from error
        if not math.isfinite(value):
            raise PrometheusError(f"{rule_name} returned a non-finite value")
        return value
