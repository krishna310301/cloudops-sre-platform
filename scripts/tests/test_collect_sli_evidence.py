import io
import json
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collect_sli_evidence import (  # noqa: E402
    EvidenceError,
    PrometheusClient,
    collect_evidence,
    write_new_json,
)


RECORDING_RULES = (
    "cloudops:sli_eligible_requests:rate5m",
    "cloudops:sli_availability:ratio_rate5m",
    "cloudops:sli_latency_le_500ms:ratio_rate5m",
)


def api_response(data):
    return {"status": "success", "data": data}


def valid_k6_summary():
    return {
        "schema_version": 1,
        "profile_id": "cloudops-read-only-sli-v1",
        "completed_at": datetime.now(UTC).isoformat(),
        "k6_version": "0.54.0",
        "configured": {
            "duration": "7m",
            "request_rate_per_second": 5,
            "route_weights": {
                "/api/summary": 8,
                "/api/services": 6,
                "/api/incidents": 3,
                "/api/deployments": 3,
            },
        },
        "observed": {
            "test_run_duration_ms": 420_000,
            "http_requests": 2_100,
            "checks_passed": 2_100,
            "checks_failed": 0,
            "dropped_iterations": 0,
        },
    }


class FakePrometheusApi:
    def __init__(self):
        self.reset()

    def reset(self):
        self.target_healths = ["up"]
        self.rule_definitions = [
            {
                "name": name,
                "health": "ok",
                "namespace": "cloudops",
                "service": "backend",
            }
            for name in RECORDING_RULES
        ]
        self.query_values = {
            RECORDING_RULES[0]: "4.5",
            RECORDING_RULES[1]: "0.997",
            RECORDING_RULES[2]: "0.94",
        }
        self.query_result_count = 1
        self.query_timestamp = time.time()
        self.query_namespace = "cloudops"
        self.query_service = "backend"
        self.requested_query_times = []

    def __call__(self, url, timeout):
        request = urlparse(url)
        if request.path == "/api/v1/status/buildinfo":
            response = api_response({"version": "3.5.2", "revision": "test-revision"})
        elif request.path == "/api/v1/targets":
            response = api_response(
                {
                    "activeTargets": [
                        {
                            "labels": {
                                "endpoint": "http",
                                "job": "serviceMonitor/cloudops/backend/0",
                                "namespace": "cloudops",
                                "service": "backend",
                            },
                            "scrapePool": "serviceMonitor/cloudops/backend/0",
                            "health": health,
                            "lastError": "" if health == "up" else "connection refused",
                            "lastScrape": datetime.now(UTC).isoformat(),
                        }
                        for health in self.target_healths
                    ]
                }
            )
        elif request.path == "/api/v1/rules":
            response = api_response(
                {
                    "groups": [
                        {
                            "name": "cloudops-sli",
                            "file": "/etc/prometheus/rules/cloudops.yaml",
                            "lastEvaluation": datetime.now(UTC).isoformat(),
                            "evaluationTime": 0.001,
                            "rules": [
                                {
                                    "name": rule["name"],
                                    "type": "recording",
                                    "query": (
                                        "sum(rate(metric{"
                                        f'namespace="{rule["namespace"]}",'
                                        f'service="{rule["service"]}"'
                                        "}[5m]))"
                                    ),
                                    "health": rule["health"],
                                    "lastError": (
                                        ""
                                        if rule["health"] == "ok"
                                        else "evaluation failed"
                                    ),
                                }
                                for rule in self.rule_definitions
                            ],
                        }
                    ]
                }
            )
        elif request.path == "/api/v1/query":
            parameters = parse_qs(request.query)
            query = parameters["query"][0]
            self.requested_query_times.append(parameters["time"][0])
            rule_name = query.split("{", maxsplit=1)[0]
            result = {
                "metric": {
                    "__name__": rule_name,
                    "namespace": self.query_namespace,
                    "service": self.query_service,
                },
                "value": [self.query_timestamp, self.query_values[rule_name]],
            }
            response = api_response(
                {
                    "resultType": "vector",
                    "result": [result.copy() for _ in range(self.query_result_count)],
                }
            )
        else:
            raise AssertionError(f"unexpected Prometheus path: {request.path}")
        return io.BytesIO(json.dumps(response).encode())


class SliEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.prometheus_api = FakePrometheusApi()
        self.urlopen_patch = patch(
            "collect_sli_evidence.urlopen", side_effect=self.prometheus_api
        )
        self.urlopen_patch.start()
        self.client = PrometheusClient("http://prometheus.test", timeout_seconds=2)

    def tearDown(self):
        self.urlopen_patch.stop()

    def write_run_files(self, directory, summary=None):
        profile = Path(directory) / "traffic.js"
        profile.write_text("export default function () {}")
        summary_path = Path(directory) / "k6-summary.json"
        summary_path.write_text(json.dumps(summary or valid_k6_summary()))
        return profile, summary_path

    def collect(self, directory, summary=None):
        profile, summary_path = self.write_run_files(directory, summary)
        return collect_evidence(
            client=self.client,
            environment="aws-eks-us-east-1",
            application_version="git-abc123",
            namespace="cloudops",
            service="backend",
            traffic_profile=profile,
            k6_summary=summary_path,
        )

    def test_collects_a_contemporaneous_pipeline_evidence_record(self):
        with tempfile.TemporaryDirectory() as directory:
            evidence = self.collect(directory)

        self.assertEqual(evidence["schema_version"], 1)
        self.assertEqual(evidence["application_version"], "git-abc123")
        self.assertEqual(evidence["prometheus"]["version"], "3.5.2")
        self.assertEqual(evidence["targets"]["matched"], 1)
        self.assertTrue(evidence["targets"]["all_healthy"])
        self.assertEqual(set(evidence["rules"]), set(RECORDING_RULES))
        self.assertEqual(evidence["slis"]["eligible_requests_per_second"], 4.5)
        self.assertEqual(evidence["slis"]["availability_ratio"], 0.997)
        self.assertEqual(evidence["slis"]["latency_le_500ms_ratio"], 0.94)
        self.assertTrue(evidence["verdict"]["pipeline_validated"])
        self.assertTrue(evidence["verdict"]["traffic_run_recorded"])
        self.assertEqual(evidence["traffic_run"]["k6_version"], "0.54.0")
        self.assertEqual(len(evidence["traffic_run"]["profile"]["sha256"]), 64)
        self.assertEqual(len(evidence["traffic_run"]["summary"]["sha256"]), 64)
        self.assertEqual(
            self.prometheus_api.requested_query_times,
            [evidence["traffic_run"]["completed_at"]] * len(RECORDING_RULES),
        )

    def test_rejects_invalid_target_or_rule_discovery(self):
        cases = (
            ("absent targets", lambda api: api.target_healths.clear(), "all matching"),
            (
                "mixed target health",
                lambda api: api.target_healths.append("down"),
                "all matching",
            ),
            (
                "missing rule",
                lambda api: api.rule_definitions.pop(),
                "missing scoped",
            ),
            (
                "unhealthy rule",
                lambda api: api.rule_definitions[0].update(health="err"),
                "unhealthy recording",
            ),
            (
                "unscoped rule",
                lambda api: api.rule_definitions[0].update(service="other"),
                "missing scoped",
            ),
            (
                "duplicate rule",
                lambda api: api.rule_definitions.append(
                    api.rule_definitions[0].copy()
                ),
                "duplicate scoped",
            ),
        )
        for name, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                self.prometheus_api.reset()
                mutate(self.prometheus_api)
                with self.assertRaisesRegex(EvidenceError, expected_error):
                    self.collect(directory)

    def test_rejects_invalid_sli_query_results(self):
        cases = (
            (
                "absent series",
                lambda api: setattr(api, "query_result_count", 0),
                "exactly one",
            ),
            (
                "multiple series",
                lambda api: setattr(api, "query_result_count", 2),
                "exactly one",
            ),
            (
                "non-numeric value",
                lambda api: api.query_values.update({RECORDING_RULES[0]: "bad"}),
                "non-numeric",
            ),
            (
                "out-of-scope series",
                lambda api: setattr(api, "query_service", "other"),
                "outside the scope",
            ),
            (
                "NaN ratio",
                lambda api: api.query_values.update({RECORDING_RULES[1]: "NaN"}),
                "finite value",
            ),
            (
                "negative rate",
                lambda api: api.query_values.update({RECORDING_RULES[0]: "-0.1"}),
                "negative request rate",
            ),
            (
                "ratio above one",
                lambda api: api.query_values.update({RECORDING_RULES[2]: "1.1"}),
                r"outside \[0, 1\]",
            ),
            (
                "sample before full window",
                lambda api: setattr(api, "query_timestamp", time.time() - 180),
                "full five-minute traffic window",
            ),
        )
        for name, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                self.prometheus_api.reset()
                mutate(self.prometheus_api)
                with self.assertRaisesRegex(EvidenceError, expected_error):
                    self.collect(directory)

    def test_rejects_an_unusable_k6_run_record(self):
        cases = (
            (
                "short traffic window",
                lambda summary: summary["observed"].update(
                    test_run_duration_ms=299_000
                ),
                "at least five minutes",
            ),
            (
                "dropped iterations",
                lambda summary: summary["observed"].update(dropped_iterations=1),
                "dropped iterations",
            ),
            (
                "configured window below five minutes",
                lambda summary: summary["configured"].update(duration="4m"),
                "configured k6 traffic",
            ),
            (
                "mismatched checks",
                lambda summary: summary["observed"].update(checks_passed=2_099),
                "counts do not match",
            ),
            (
                "invalid request rate",
                lambda summary: summary["configured"].update(
                    request_rate_per_second=0
                ),
                "invalid traffic configuration",
            ),
            (
                "unknown k6 version",
                lambda summary: summary.update(k6_version="unknown"),
                "executed k6 version",
            ),
            (
                "stale run",
                lambda summary: summary.update(
                    completed_at=datetime.fromtimestamp(
                        time.time() - 121, UTC
                    ).isoformat()
                ),
                "outside the evidence collection time window",
            ),
        )
        for name, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                summary = valid_k6_summary()
                mutate(summary)
                with self.assertRaisesRegex(EvidenceError, expected_error):
                    self.collect(directory, summary)

    def test_records_failed_response_checks_instead_of_selecting_them_out(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = valid_k6_summary()
            summary["observed"].update(checks_passed=2_099, checks_failed=1)
            self.prometheus_api.query_values[RECORDING_RULES[1]] = "0.95"

            evidence = self.collect(directory, summary)

        self.assertEqual(evidence["traffic_run"]["observed"]["checks_failed"], 1)
        self.assertEqual(evidence["slis"]["availability_ratio"], 0.95)

    def test_concurrent_writers_cannot_overwrite_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "evidence.json"

            def attempt(writer):
                try:
                    write_new_json(output, {"writer": writer})
                    return "written"
                except EvidenceError:
                    return "rejected"

            with ThreadPoolExecutor(max_workers=2) as executor:
                outcomes = list(executor.map(attempt, (1, 2)))

            self.assertCountEqual(outcomes, ["written", "rejected"])
            self.assertIn(json.loads(output.read_text())["writer"], {1, 2})

    def test_serialization_failure_does_not_publish_partial_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "evidence.json"

            with self.assertRaises(TypeError):
                write_new_json(output, {"not_json": object()})

            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
