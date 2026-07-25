import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compile_hpa_evidence import compile_evidence, write_new_json  # noqa: E402


def valid_k6_summary():
    return {
        "schema_version": 1,
        "profile_id": "cloudops-hpa-v2",
        "run_id": "aws-v1.2.1-20260725",
        "completed_at": "2026-07-25T22:10:00+00:00",
        "k6_version": "0.54.0",
        "configured": {
            "target_path": "/api/demo/cpu",
            "cpu_duration_ms": 350,
            "smoke_test": False,
            "stages": [
                {"duration": "1m", "target": 20},
                {"duration": "4m", "target": 60},
                {"duration": "2m", "target": 60},
                {"duration": "2m", "target": 0},
            ],
        },
        "observed": {
            "test_run_duration_ms": 540_000,
            "http_requests": 100,
            "checks_passed": 198,
            "checks_failed": 2,
            "dropped_iterations": 0,
            "status_200": 99,
            "unexpected_http_statuses": 1,
            "transport_errors": 0,
            "invalid_hpa_responses": 0,
            "status_classes": {
                "transport": 0,
                "2xx": 99,
                "3xx": 0,
                "4xx": 0,
                "5xx": 1,
            },
            "http_req_failed_rate": 0.01,
            "latency_ms": {
                "p50": 410.0,
                "p90": 1200.0,
                "p95": 1520.0,
                "p99": 2100.0,
            },
        },
    }


def valid_timeline():
    samples = [
        {
            "timestamp": "2026-07-25T22:00:00+00:00",
            "hpa": {
                "current_replicas": 2,
                "desired_replicas": 2,
                "current_cpu_percent": 2,
                "target_cpu_percent": 60,
            },
            "deployment": {
                "desired_replicas": 2,
                "ready_replicas": 2,
                "available_replicas": 2,
            },
            "pods": {"total": 2, "ready": 2, "restarts": 0},
        },
        {
            "timestamp": "2026-07-25T22:04:00+00:00",
            "hpa": {
                "current_replicas": 6,
                "desired_replicas": 6,
                "current_cpu_percent": 444,
                "target_cpu_percent": 60,
            },
            "deployment": {
                "desired_replicas": 6,
                "ready_replicas": 6,
                "available_replicas": 6,
            },
            "pods": {"total": 6, "ready": 6, "restarts": 0},
        },
    ]
    for minute in (12, 13, 14):
        samples.append(
            {
                "timestamp": f"2026-07-25T22:{minute}:00+00:00",
                "hpa": {
                    "current_replicas": 2,
                    "desired_replicas": 2,
                    "current_cpu_percent": 2,
                    "target_cpu_percent": 60,
                },
                "deployment": {
                    "desired_replicas": 2,
                    "ready_replicas": 2,
                    "available_replicas": 2,
                },
                "pods": {"total": 2, "ready": 2, "restarts": 0},
            }
        )
    return {
        "schema_version": 1,
        "profile_id": "cloudops-hpa-timeline-v1",
        "run_id": "aws-v1.2.1-20260725",
        "sample_interval_seconds": 15,
        "samples": samples,
    }


def valid_context(workload_sha256):
    return {
        "schema_version": 1,
        "run_id": "aws-v1.2.1-20260725",
        "environment": "aws-eks-us-east-1",
        "application_version": "v1.2.0",
        "git_commit": "c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8",
        "cluster_version": "1.35",
        "k6_version": "0.54.0",
        "k6_image_digest": "sha256:" + ("c" * 64),
        "workload_sha256": workload_sha256,
        "namespace": "cloudops",
        "service": "backend",
        "images": {
            "backend": "sha256:" + ("a" * 64),
            "frontend": "sha256:" + ("b" * 64),
        },
    }


class HpaEvidenceTest(unittest.TestCase):
    def write_inputs(self, directory):
        workload = Path(directory) / "k6-load-test.js"
        workload.write_text("export default function () {}\n")
        workload_sha256 = hashlib.sha256(workload.read_bytes()).hexdigest()
        paths = {}
        payloads = {
            "k6_summary": valid_k6_summary(),
            "timeline": valid_timeline(),
            "context": valid_context(workload_sha256),
        }
        for name, payload in payloads.items():
            path = Path(directory) / f"{name}.json"
            path.write_text(json.dumps(payload))
            paths[name] = path
        paths["workload"] = workload
        failure_log = Path(directory) / "hpa-failures.jsonl"
        failure_log.write_text(
            json.dumps(
                {
                    "level": "error",
                    "msg": json.dumps(
                        {
                            "event": "hpa_request_failed",
                            "reason": "unexpected_http_status",
                            "run_id": "aws-v1.2.1-20260725",
                            "status": 500,
                            "error_code": 1500,
                            "request_id": "request-1",
                            "vu": 1,
                            "iteration": 42,
                        }
                    ),
                    "source": "console",
                    "time": "2026-07-25T22:05:00Z",
                }
            )
            + "\n"
        )
        paths["failure_log"] = failure_log
        return paths

    def test_compiles_scale_and_request_findings_from_public_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            evidence = compile_evidence(**paths)

        self.assertEqual(evidence["schema_version"], 1)
        self.assertEqual(evidence["application"]["version"], "v1.2.0")
        self.assertEqual(evidence["hpa"]["baseline_replicas"], 2)
        self.assertEqual(evidence["hpa"]["maximum_replicas"], 6)
        self.assertEqual(evidence["hpa"]["maximum_cpu_percent"], 444)
        self.assertEqual(evidence["requests"]["http_requests"], 100)
        self.assertEqual(evidence["requests"]["failed_requests"], 1)
        self.assertEqual(evidence["requests"]["failure_rate"], 0.01)
        self.assertEqual(evidence["requests"]["failure_events_recorded"], 1)
        self.assertTrue(evidence["verdict"]["scale_out_observed"])
        self.assertTrue(evidence["verdict"]["stable_scale_in_observed"])
        self.assertTrue(evidence["verdict"]["below_five_percent_failure_threshold"])
        self.assertFalse(evidence["verdict"]["below_one_percent_failure_threshold"])
        self.assertEqual(len(evidence["artifacts"]["workload"]["sha256"]), 64)

    def test_rejects_an_unrecognized_hpa_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            summary["profile_id"] = "untrusted-profile"
            paths["k6_summary"].write_text(json.dumps(summary))

            with self.assertRaisesRegex(RuntimeError, "CloudOps HPA profile"):
                compile_evidence(**paths)

    def test_rejects_internally_inconsistent_request_counts(self):
        mutations = (
            (
                "status partition",
                lambda observed: observed.update(status_200=98),
                "status and transport counts",
            ),
            (
                "response checks",
                lambda observed: observed.update(checks_passed=197),
                "response-check counts",
            ),
        )
        for name, mutate, expected_error in mutations:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                summary = json.loads(paths["k6_summary"].read_text())
                mutate(summary["observed"])
                paths["k6_summary"].write_text(json.dumps(summary))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_rejects_check_failures_hidden_behind_zero_categorized_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            summary["observed"].update(
                status_200=100,
                unexpected_http_statuses=0,
                checks_passed=199,
                checks_failed=1,
                http_req_failed_rate=0,
            )
            summary["observed"]["status_classes"].update({"2xx": 100, "5xx": 0})
            paths["k6_summary"].write_text(json.dumps(summary))
            paths["failure_log"].write_text("")

            with self.assertRaisesRegex(RuntimeError, "categorized failures"):
                compile_evidence(**paths)

    def test_rejects_missing_scale_out_or_stable_scale_in(self):
        mutations = (
            (
                "no scale out",
                lambda samples: samples[1]["hpa"].update(
                    current_replicas=2,
                    desired_replicas=2,
                    current_cpu_percent=59,
                ),
                "scale-out observation",
            ),
            (
                "no stable scale in",
                lambda samples: samples[-1]["hpa"].update(
                    current_replicas=3,
                    desired_replicas=3,
                ),
                "three stable scale-in",
            ),
        )
        for name, mutate, expected_error in mutations:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                timeline = json.loads(paths["timeline"].read_text())
                mutate(timeline["samples"])
                paths["timeline"].write_text(json.dumps(timeline))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_requires_every_scale_in_signal_to_return_to_baseline(self):
        mutations = (
            ("HPA desired replicas", "hpa", "desired_replicas"),
            ("Deployment desired replicas", "deployment", "desired_replicas"),
            (
                "Deployment available replicas",
                "deployment",
                "available_replicas",
            ),
            ("pod count", "pods", "total"),
        )
        for name, section, field in mutations:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                timeline = json.loads(paths["timeline"].read_text())
                timeline["samples"][-1][section][field] = 3
                paths["timeline"].write_text(json.dumps(timeline))

                with self.assertRaisesRegex(RuntimeError, "three stable scale-in"):
                    compile_evidence(**paths)

    def test_counts_an_invalid_200_body_as_a_functional_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            summary["observed"].update(
                status_200=100,
                unexpected_http_statuses=0,
                invalid_hpa_responses=1,
                http_req_failed_rate=0,
                checks_passed=199,
                checks_failed=1,
            )
            summary["observed"]["status_classes"].update({"2xx": 100, "5xx": 0})
            paths["k6_summary"].write_text(json.dumps(summary))
            event_line = json.loads(paths["failure_log"].read_text())
            event = json.loads(event_line["msg"])
            event.update(reason="invalid_hpa_response", status=200, error_code=0)
            event_line["msg"] = json.dumps(event)
            paths["failure_log"].write_text(json.dumps(event_line) + "\n")

            evidence = compile_evidence(**paths)

        self.assertEqual(evidence["requests"]["http_failed_requests"], 0)
        self.assertEqual(evidence["requests"]["failed_requests"], 1)
        self.assertEqual(evidence["requests"]["failure_rate"], 0.01)
        self.assertEqual(
            evidence["request_failure_events"][0]["reason"],
            "invalid_hpa_response",
        )

    def test_rejects_mismatched_provenance(self):
        cases = (
            (
                "run ID",
                "timeline",
                lambda payload: payload.update(run_id="different-run"),
                "matching non-empty run ID",
            ),
            (
                "fixed commit",
                "context",
                lambda payload: payload.update(git_commit="d" * 40),
                "git commit",
            ),
            (
                "workload hash",
                "context",
                lambda payload: payload.update(workload_sha256="0" * 64),
                "workload hash",
            ),
            (
                "k6 version",
                "context",
                lambda payload: payload.update(k6_version="0.53.0"),
                "k6 versions must match",
            ),
            (
                "context schema",
                "context",
                lambda payload: payload.update(schema_version=2),
                "AWS validation schema",
            ),
            (
                "AWS region",
                "context",
                lambda payload: payload.update(environment="aws-eks-us-west-2"),
                "environment must be aws-eks-us-east-1",
            ),
        )
        for name, artifact, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                path = paths[artifact]
                payload = json.loads(path.read_text())
                mutate(payload)
                path.write_text(json.dumps(payload))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_rejects_timeline_without_temporal_cpu_correlation(self):
        cases = (
            (
                "collector starts late",
                lambda timeline: timeline["samples"][0].update(
                    timestamp="2026-07-25T22:02:00+00:00"
                ),
                "begin no later",
            ),
            (
                "collector stops at completion",
                lambda timeline: [
                    sample.update(timestamp=timestamp)
                    for sample, timestamp in zip(
                        timeline["samples"][-3:],
                        (
                            "2026-07-25T22:08:00+00:00",
                            "2026-07-25T22:09:00+00:00",
                            "2026-07-25T22:10:00+00:00",
                        ),
                    )
                ],
                "continue beyond",
            ),
            (
                "no CPU breach",
                lambda timeline: timeline["samples"][1]["hpa"].update(
                    current_cpu_percent=60
                ),
                "no CPU utilization above",
            ),
        )
        for name, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                timeline = json.loads(paths["timeline"].read_text())
                mutate(timeline)
                paths["timeline"].write_text(json.dumps(timeline))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_rejects_missing_or_inconsistent_failure_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            paths["failure_log"].write_text("")

            with self.assertRaisesRegex(RuntimeError, "failure-event categories"):
                compile_evidence(**paths)

    def test_rejects_a_failure_event_in_the_wrong_category(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            line = json.loads(paths["failure_log"].read_text())
            event = json.loads(line["msg"])
            event.update(reason="invalid_hpa_response", status=200)
            line["msg"] = json.dumps(event)
            paths["failure_log"].write_text(json.dumps(line) + "\n")

            with self.assertRaisesRegex(RuntimeError, "failure-event categories"):
                compile_evidence(**paths)

    def test_rejects_a_failure_event_in_the_wrong_http_class(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            line = json.loads(paths["failure_log"].read_text())
            event = json.loads(line["msg"])
            event["status"] = 404
            line["msg"] = json.dumps(event)
            paths["failure_log"].write_text(json.dumps(line) + "\n")

            with self.assertRaisesRegex(RuntimeError, "HTTP classes"):
                compile_evidence(**paths)

    def test_rejects_duplicate_failure_iterations(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            summary["observed"].update(
                status_200=98,
                unexpected_http_statuses=2,
                checks_passed=196,
                checks_failed=4,
                http_req_failed_rate=0.02,
            )
            summary["observed"]["status_classes"].update({"2xx": 98, "5xx": 2})
            paths["k6_summary"].write_text(json.dumps(summary))
            event_line = paths["failure_log"].read_text()
            paths["failure_log"].write_text(event_line + event_line)

            with self.assertRaisesRegex(RuntimeError, "duplicate iteration"):
                compile_evidence(**paths)

    def test_rejects_scale_in_samples_that_are_too_close_together(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            timeline = json.loads(paths["timeline"].read_text())
            for sample, timestamp in zip(
                timeline["samples"][-3:],
                (
                    "2026-07-25T22:12:00.000+00:00",
                    "2026-07-25T22:12:00.001+00:00",
                    "2026-07-25T22:12:00.002+00:00",
                ),
            ):
                sample["timestamp"] = timestamp
            paths["timeline"].write_text(json.dumps(timeline))

            with self.assertRaisesRegex(RuntimeError, "capture interval"):
                compile_evidence(**paths)

    def test_rejects_incomplete_latency_percentiles(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            del summary["observed"]["latency_ms"]["p99"]
            paths["k6_summary"].write_text(json.dumps(summary))

            with self.assertRaisesRegex(RuntimeError, "p50, p90, p95, and p99"):
                compile_evidence(**paths)

    def test_rejects_non_finite_metrics_and_unsafe_failure_fields(self):
        cases = (
            (
                "non-finite failure rate",
                "k6_summary",
                lambda payload: payload["observed"].update(
                    http_req_failed_rate=float("nan")
                ),
                "HTTP failure rate must be finite",
            ),
            (
                "unsafe request ID",
                "failure_log",
                lambda payload: payload.update(request_id="token value"),
                "unsafe request ID",
            ),
        )
        for name, artifact, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                if artifact == "k6_summary":
                    payload = json.loads(paths[artifact].read_text())
                    mutate(payload)
                    paths[artifact].write_text(json.dumps(payload))
                else:
                    line = json.loads(paths[artifact].read_text())
                    payload = json.loads(line["msg"])
                    mutate(payload)
                    line["msg"] = json.dumps(payload)
                    paths[artifact].write_text(json.dumps(line) + "\n")

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_surfaces_pod_unavailability_and_restarts_as_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            timeline = json.loads(paths["timeline"].read_text())
            timeline["samples"][1]["pods"].update(ready=5, restarts=1)
            timeline["samples"][1]["deployment"].update(
                ready_replicas=5,
                available_replicas=5,
            )
            paths["timeline"].write_text(json.dumps(timeline))

            evidence = compile_evidence(**paths)

        self.assertTrue(evidence["verdict"]["pod_unavailability_observed"])
        self.assertTrue(
            evidence["verdict"]["deployment_replica_shortfall_observed"]
        )
        self.assertTrue(evidence["verdict"]["pod_restarts_observed"])
        self.assertEqual(evidence["hpa"]["maximum_pod_restarts"], 1)

    def test_rejects_missing_release_identity(self):
        mutations = (
            (
                "application version",
                lambda context: context.update(application_version=""),
                "application version",
            ),
            (
                "cluster version",
                lambda context: context.update(cluster_version=""),
                "cluster version",
            ),
            (
                "image digest",
                lambda context: context["images"].update(backend="latest"),
                "image digest",
            ),
        )
        for name, mutate, expected_error in mutations:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                context = json.loads(paths["context"].read_text())
                mutate(context)
                paths["context"].write_text(json.dumps(context))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_refuses_to_overwrite_an_evidence_record(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "hpa-evidence.json"
            write_new_json(output, {"writer": 1})

            with self.assertRaisesRegex(RuntimeError, "refusing to overwrite"):
                write_new_json(output, {"writer": 2})

            self.assertEqual(json.loads(output.read_text()), {"writer": 1})

    def test_rejects_an_untrustworthy_timeline_or_reported_failure_rate(self):
        cases = (
            (
                "wrong timeline profile",
                "timeline",
                lambda payload: payload.update(profile_id="other"),
                "HPA timeline profile",
            ),
            (
                "unordered timeline",
                "timeline",
                lambda payload: payload["samples"][1].update(
                    timestamp="2026-07-25T21:59:00+00:00"
                ),
                "chronological",
            ),
            (
                "unready baseline",
                "timeline",
                lambda payload: payload["samples"][0]["pods"].update(ready=1),
                "healthy two-replica baseline",
            ),
            (
                "reported failure rate mismatch",
                "k6_summary",
                lambda payload: payload["observed"].update(
                    http_req_failed_rate=0.25
                ),
                "reported failure rate",
            ),
        )
        for name, artifact, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                path = paths[artifact]
                payload = json.loads(path.read_text())
                mutate(payload)
                path.write_text(json.dumps(payload))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_rejects_incomplete_or_non_evidence_hpa_runs(self):
        cases = (
            (
                "unknown k6 version",
                lambda summary: summary.update(k6_version="unknown"),
                "executed k6 version",
            ),
            (
                "smoke run",
                lambda summary: summary["configured"].update(smoke_test=True),
                "full HPA workload",
            ),
            (
                "wrong target",
                lambda summary: summary["configured"].update(
                    target_path="/api/summary"
                ),
                "bounded CPU endpoint",
            ),
            (
                "dropped iterations",
                lambda summary: summary["observed"].update(dropped_iterations=1),
                "dropped iterations",
            ),
            (
                "short run",
                lambda summary: summary["observed"].update(
                    test_run_duration_ms=479_000
                ),
                "at least eight minutes",
            ),
        )
        for name, mutate, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                paths = self.write_inputs(directory)
                summary = json.loads(paths["k6_summary"].read_text())
                mutate(summary)
                paths["k6_summary"].write_text(json.dumps(summary))

                with self.assertRaisesRegex(RuntimeError, expected_error):
                    compile_evidence(**paths)

    def test_cli_reports_invalid_evidence_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = self.write_inputs(directory)
            summary = json.loads(paths["k6_summary"].read_text())
            summary["profile_id"] = "untrusted-profile"
            paths["k6_summary"].write_text(json.dumps(summary))
            output = Path(directory) / "evidence.json"

            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parents[1]
                        / "compile_hpa_evidence.py"
                    ),
                    "--k6-summary",
                    str(paths["k6_summary"]),
                    "--timeline",
                    str(paths["timeline"]),
                    "--context",
                    str(paths["context"]),
                    "--workload",
                    str(paths["workload"]),
                    "--failure-log",
                    str(paths["failure_log"]),
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 2)
            self.assertIn("CloudOps HPA profile", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
