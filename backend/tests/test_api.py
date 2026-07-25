import logging
import os
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

test_db = Path(f"/tmp/cloudops_sre_platform_test_{os.getpid()}.db")
if test_db.exists():
    test_db.unlink()

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{test_db}"
os.environ["CORS_ORIGINS"] = "http://testserver"
os.environ["DEMO_MODE"] = "false"
os.environ["PROMETHEUS_NAMESPACE"] = "test"
os.environ["PROMETHEUS_SERVICE"] = "backend"

from app import main as main_module  # noqa: E402

app = main_module.app


def prometheus_sample_value(payload: str, sample: str) -> float:
    match = re.search(rf"^{re.escape(sample)} ([0-9.eE+-]+)$", payload, re.MULTILINE)
    return float(match.group(1)) if match else 0.0


def test_request_id_header_is_generated_when_missing():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["X-Request-ID"]


def test_request_id_header_is_echoed_and_logged(caplog):
    request_id = "test-request-123"

    with TestClient(app) as client:
        with caplog.at_level(logging.INFO):
            response = client.get("/health", headers={"X-Request-ID": request_id})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id

    request_logs = [
        record for record in caplog.records if record.getMessage() == "request completed"
    ]
    assert any(
        record.request_id == request_id
        and record.http["method"] == "GET"
        and record.http["path"] == "/health"
        and record.http["status_code"] == 200
        for record in request_logs
    )


def test_incident_event_logs_include_request_and_resource_context(caplog):
    request_id = "incident-log-test-123"

    with TestClient(app) as client:
        service_id = client.get("/services").json()[0]["id"]

        with caplog.at_level(logging.INFO):
            incident_response = client.post(
                "/incidents",
                headers={"X-Request-ID": request_id},
                json={
                    "service_id": service_id,
                    "title": "Synthetic API latency above SLO",
                    "severity": "P2",
                    "status": "investigating",
                },
            )
            incident = incident_response.json()
            client.patch(
                f"/incidents/{incident['id']}/resolve",
                json={"message": "Resolved synthetic logging test incident."},
            )

    assert incident_response.status_code == 201

    incident_logs = [
        record for record in caplog.records if record.getMessage() == "incident created"
    ]
    assert any(
        record.request_id == request_id
        and record.event == "incident.created"
        and record.incident_id == incident["id"]
        and record.service_id == service_id
        and record.severity == "P2"
        for record in incident_logs
    )


def test_deployment_event_logs_include_request_and_resource_context(caplog):
    request_id = "deployment-log-test-123"

    with TestClient(app) as client:
        service_id = client.get("/services").json()[0]["id"]

        with caplog.at_level(logging.INFO):
            deployment_response = client.post(
                "/deployments",
                headers={"X-Request-ID": request_id},
                json={
                    "service_id": service_id,
                    "version": "v8.8.8-log-test",
                    "commit_sha": "def5678",
                    "status": "success",
                },
            )

    assert deployment_response.status_code == 201
    deployment = deployment_response.json()

    deployment_logs = [
        record for record in caplog.records if record.getMessage() == "deployment registered"
    ]
    assert any(
        record.request_id == request_id
        and record.event == "deployment.registered"
        and record.deployment_id == deployment["id"]
        and record.service_id == service_id
        and record.deployment_status == "success"
        and record.commit_sha == "def5678"
        for record in deployment_logs
    )


def test_health_and_seeded_summary():
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "environment": "test"}

        live = client.get("/live")
        assert live.status_code == 200
        assert live.json() == {"status": "alive", "environment": "test"}

        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json() == {
            "status": "ready",
            "database": "reachable",
            "environment": "test",
        }

        summary = client.get("/summary")
        assert summary.status_code == 200
        payload = summary.json()
        assert payload["write_operations_enabled"] is True
        assert payload["total_services"] == 3
        assert payload["open_incidents"] == 1
        assert payload["failed_deployments"] == 1
        assert payload["current_platform_status"] == "critical"
        assert payload["services_meeting_slo"] == 2
        assert payload["services_breaching_slo"] == 1
        assert payload["average_sli_uptime_percent"] == 66.67
        checkout_reliability = next(
            item for item in payload["service_reliability"] if item["name"] == "checkout-web"
        )
        assert checkout_reliability["slo_target"] == 99.9
        assert checkout_reliability["sli_uptime_percent"] == 0.0
        assert checkout_reliability["error_budget_status"] == "exhausted"


def test_readiness_reports_database_failure_without_failing_liveness():
    class UnavailableDatabase:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, RuntimeError("database unavailable"))

    def unavailable_database():
        yield UnavailableDatabase()

    app.dependency_overrides[main_module.get_db] = unavailable_database
    try:
        with TestClient(app) as client:
            ready = client.get("/ready")
            live = client.get("/live")
    finally:
        app.dependency_overrides.pop(main_module.get_db, None)

    assert ready.status_code == 503
    assert ready.json() == {"detail": "Database readiness check failed"}
    assert live.status_code == 200


def test_read_only_mode_allows_reads_and_rejects_mutations():
    original = main_module.settings.read_only_mode
    main_module.settings.read_only_mode = True
    try:
        with TestClient(app) as client:
            services = client.get("/services")
            service_id = services.json()[0]["id"]
            create_service = client.post(
                "/services",
                json={
                    "name": "blocked-service",
                    "owner": "Platform SRE",
                    "environment": "staging",
                    "status": "healthy",
                    "slo_target": 99.9,
                    "service_url": "https://blocked.internal.example.com",
                    "current_version": "v1.0.0",
                },
            )
            update_service = client.patch(
                f"/services/{service_id}/status",
                json={"status": "degraded"},
            )
            summary = client.get("/summary")
    finally:
        main_module.settings.read_only_mode = original

    assert services.status_code == 200
    assert create_service.status_code == 403
    assert create_service.json() == {
        "detail": "Write operations are disabled in this environment"
    }
    assert update_service.status_code == 403
    assert summary.status_code == 200
    assert summary.json()["write_operations_enabled"] is False


def test_sli_endpoint_reports_prometheus_recording_rule_values():
    class FakePrometheus:
        def query_scalar(self, rule_name: str, namespace: str, service: str):
            assert namespace == "test"
            assert service == "backend"
            return {
                "cloudops:sli_eligible_requests:rate5m": 2.5,
                "cloudops:sli_availability:ratio_rate5m": 0.9995,
                "cloudops:sli_latency_le_500ms:ratio_rate5m": 0.987,
            }[rule_name]

    app.dependency_overrides[main_module.get_prometheus_client] = FakePrometheus
    try:
        with TestClient(app) as client:
            response = client.get("/sli")
    finally:
        app.dependency_overrides.pop(main_module.get_prometheus_client, None)

    assert response.status_code == 200
    assert response.json() == {
        "source": "prometheus-recording-rules",
        "source_state": "available",
        "window": "5m",
        "namespace": "test",
        "service": "backend",
        "eligible_requests_per_second": 2.5,
        "availability_ratio": 0.9995,
        "latency_le_500ms_ratio": 0.987,
    }


def test_sli_endpoint_distinguishes_unconfigured_and_unavailable_sources():
    app.dependency_overrides[main_module.get_prometheus_client] = lambda: None
    try:
        with TestClient(app) as client:
            unconfigured = client.get("/sli")
    finally:
        app.dependency_overrides.pop(main_module.get_prometheus_client, None)

    class UnavailablePrometheus:
        def query_scalar(self, *_args):
            raise main_module.PrometheusError("connection refused")

    app.dependency_overrides[main_module.get_prometheus_client] = UnavailablePrometheus
    try:
        with TestClient(app) as client:
            unavailable = client.get("/sli")
    finally:
        app.dependency_overrides.pop(main_module.get_prometheus_client, None)

    assert unconfigured.status_code == 200
    assert unconfigured.json()["source_state"] == "unconfigured"
    assert unconfigured.json()["availability_ratio"] is None
    assert unavailable.status_code == 200
    assert unavailable.json()["source_state"] == "unavailable"
    assert unavailable.json()["availability_ratio"] is None


def test_sli_endpoint_rejects_out_of_range_recording_rule_values():
    class InvalidPrometheus:
        def query_scalar(self, rule_name: str, *_args):
            return {
                "cloudops:sli_eligible_requests:rate5m": 2.5,
                "cloudops:sli_availability:ratio_rate5m": 1.2,
                "cloudops:sli_latency_le_500ms:ratio_rate5m": 0.99,
            }[rule_name]

    app.dependency_overrides[main_module.get_prometheus_client] = InvalidPrometheus
    try:
        with TestClient(app) as client:
            response = client.get("/sli")
    finally:
        app.dependency_overrides.pop(main_module.get_prometheus_client, None)

    assert response.status_code == 200
    assert response.json()["source_state"] == "unavailable"
    assert response.json()["eligible_requests_per_second"] is None
    assert response.json()["availability_ratio"] is None
    assert response.json()["latency_le_500ms_ratio"] is None


def test_prometheus_metrics_use_route_templates_without_resource_ids():
    with TestClient(app) as client:
        missing_service_id = 987654321
        before = client.get("/metrics").text
        missing_service = client.patch(
            f"/services/{missing_service_id}/status",
            json={"status": "degraded"},
        )
        metrics = client.get("/metrics")

    assert missing_service.status_code == 404
    assert metrics.status_code == 200
    assert metrics.headers["content-type"].startswith("text/plain")

    payload = metrics.text
    assert "cloudops_app_info" in payload
    request_sample = (
        'cloudops_http_requests_total{method="PATCH",'
        'route="/services/{service_id}/status",status_code="404"}'
    )
    duration_sample = (
        'cloudops_http_request_duration_seconds_count{method="PATCH",'
        'route="/services/{service_id}/status"}'
    )
    assert prometheus_sample_value(payload, request_sample) == (
        prometheus_sample_value(before, request_sample) + 1
    )
    assert prometheus_sample_value(payload, duration_sample) == (
        prometheus_sample_value(before, duration_sample) + 1
    )
    assert str(missing_service_id) not in payload


def test_prometheus_metrics_bound_unknown_http_methods():
    unknown_method = "USER_CONTROLLED_METHOD_ABC"

    with TestClient(app) as client:
        response = client.request(unknown_method, "/health")
        metrics = client.get("/metrics")

    assert response.status_code == 405
    assert (
        'cloudops_http_requests_total{method="OTHER",route="/health",status_code="405"}'
        in metrics.text
    )
    assert unknown_method not in metrics.text


def test_bounded_cpu_demo_endpoint_is_disabled_by_default():
    with TestClient(app) as client:
        response = client.get("/demo/cpu?duration_ms=10")
    assert response.status_code == 404


def test_bounded_cpu_demo_endpoint_when_explicitly_enabled():
    original = main_module.settings.demo_mode
    main_module.settings.demo_mode = True
    try:
        with TestClient(app) as client:
            response = client.get("/demo/cpu?duration_ms=10")
        assert response.status_code == 200
        payload = response.json()
        assert payload["purpose"] == "hpa-demo"
        assert payload["requested_ms"] == 10
        assert payload["iterations"] > 0
    finally:
        main_module.settings.demo_mode = original


def test_service_create_and_status_update():
    with TestClient(app) as client:
        response = client.post(
            "/services",
            json={
                "name": "orders-api-test",
                "owner": "Platform SRE",
                "environment": "staging",
                "status": "healthy",
                "slo_target": 99.9,
                "service_url": "https://orders.internal.example.com",
                "current_version": "v1.0.0",
            },
        )
        assert response.status_code == 201
        service = response.json()
        assert service["name"] == "orders-api-test"

        status_response = client.patch(
            f"/services/{service['id']}/status",
            json={"status": "degraded"},
        )
        assert status_response.status_code == 200
        assert status_response.json()["status"] == "degraded"


def test_incident_timeline_and_resolution():
    with TestClient(app) as client:
        service_id = client.get("/services").json()[0]["id"]

        incident_response = client.post(
            "/incidents",
            json={
                "service_id": service_id,
                "title": "Synthetic health check failures",
                "severity": "P2",
                "status": "investigating",
            },
        )
        assert incident_response.status_code == 201
        incident = incident_response.json()

        update_response = client.post(
            f"/incidents/{incident['id']}/updates",
            json={
                "message": "Identified failing readiness probe after deployment.",
                "status": "identified",
            },
        )
        assert update_response.status_code == 201
        assert update_response.json()["status"] == "identified"
        assert len(update_response.json()["updates"]) == 2

        resolve_response = client.patch(
            f"/incidents/{incident['id']}/resolve",
            json={"message": "Rolled back deployment and service recovered."},
        )
        assert resolve_response.status_code == 200
        resolved = resolve_response.json()
        assert resolved["status"] == "resolved"
        assert resolved["resolved_at"] is not None
        assert resolved["mttr_minutes"] is not None


def test_deployment_registration():
    with TestClient(app) as client:
        service_id = client.get("/services").json()[0]["id"]

        response = client.post(
            "/deployments",
            json={
                "service_id": service_id,
                "version": "v9.9.9-test",
                "commit_sha": "abc1234",
                "status": "success",
            },
        )
        assert response.status_code == 201
        deployment = response.json()
        assert deployment["version"] == "v9.9.9-test"
        assert deployment["commit_sha"] == "abc1234"

        deployments = client.get("/deployments").json()
        assert any(item["version"] == "v9.9.9-test" for item in deployments)
