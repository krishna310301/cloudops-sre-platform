from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from app import __version__

KNOWN_HTTP_METHODS = frozenset(
    {"DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"}
)

HTTP_REQUESTS = Counter(
    "cloudops_http_requests_total",
    "HTTP requests completed by the CloudOps API.",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION = Histogram(
    "cloudops_http_request_duration_seconds",
    "CloudOps API request duration in seconds.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)

APP_INFO = Gauge(
    "cloudops_app_info",
    "CloudOps API application information.",
    ["version"],
)
APP_INFO.labels(version=__version__).set(1)


def record_http_request(
    *,
    method: str,
    route: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    normalized_method = method if method in KNOWN_HTTP_METHODS else "OTHER"
    HTTP_REQUESTS.labels(
        method=normalized_method,
        route=route,
        status_code=str(status_code),
    ).inc()
    HTTP_REQUEST_DURATION.labels(method=normalized_method, route=route).observe(
        duration_seconds
    )


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
