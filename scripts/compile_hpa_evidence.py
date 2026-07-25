#!/usr/bin/env python3
"""Compile sanitized HPA validation artifacts into one evidence record."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path


EXPECTED_APPLICATION_VERSION = "v1.2.0"
EXPECTED_GIT_COMMIT = "c38d2db36ec4438cc3ec0c629abe36c8bb0e04c8"
EXPECTED_CLUSTER_VERSION = "1.35"
EXPECTED_TARGET_PATH = "/api/demo/cpu"
EXPECTED_ENVIRONMENT = "aws-eks-us-east-1"
EXPECTED_NAMESPACE = "cloudops"
EXPECTED_SERVICE = "backend"
MINIMUM_RUN_DURATION_MS = 480_000
STABLE_SCALE_IN_SAMPLES = 3
EXPECTED_SAMPLE_INTERVAL_SECONDS = 15
EXPECTED_STAGES = [
    {"duration": "1m", "target": 20},
    {"duration": "4m", "target": 60},
    {"duration": "2m", "target": 60},
    {"duration": "2m", "target": 0},
]


class EvidenceError(RuntimeError):
    """Raised when HPA artifacts cannot support a credible evidence record."""


def load_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceError(f"cannot read JSON artifact {path}: {error}") from error
    if not isinstance(payload, dict):
        raise EvidenceError(f"JSON artifact must contain an object: {path}")
    return payload


def artifact_record(path: Path) -> dict[str, str]:
    return {
        "path": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def write_new_json(path: Path, payload: dict) -> None:
    rendered_payload = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        ) as temporary_file:
            temporary_file.write(rendered_payload)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
            temporary_path = Path(temporary_file.name)
        os.link(temporary_path, path)
    except FileExistsError as error:
        raise EvidenceError(
            f"refusing to overwrite existing evidence: {path}"
        ) from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def parse_timestamp(value: object, description: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as error:
        raise EvidenceError(f"{description} contains an invalid timestamp") from error
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise EvidenceError(f"{description} timestamp must include a timezone")
    return timestamp


def finite_float(value: object, description: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise EvidenceError(f"{description} must be numeric") from error
    if not math.isfinite(number):
        raise EvidenceError(f"{description} must be finite")
    return number


def validate_profile(summary: dict, timeline: dict) -> None:
    if (
        summary.get("schema_version") != 1
        or summary.get("profile_id") != "cloudops-hpa-v2"
    ):
        raise EvidenceError("k6 summary does not use the CloudOps HPA profile")
    configured = summary.get("configured", {})
    if (
        configured.get("smoke_test") is not False
        or configured.get("stages") != EXPECTED_STAGES
    ):
        raise EvidenceError("k6 summary must represent the full HPA workload")
    if configured.get("target_path") != EXPECTED_TARGET_PATH:
        raise EvidenceError("HPA workload must target the bounded CPU endpoint")
    if configured.get("cpu_duration_ms") != 350:
        raise EvidenceError("HPA workload must use the reviewed CPU duration")
    if (
        timeline.get("schema_version") != 1
        or timeline.get("profile_id") != "cloudops-hpa-timeline-v1"
    ):
        raise EvidenceError(
            "timeline does not use the CloudOps HPA timeline profile"
        )
    if timeline.get("sample_interval_seconds") != EXPECTED_SAMPLE_INTERVAL_SECONDS:
        raise EvidenceError("timeline must use the reviewed 15-second interval")


def validate_provenance(
    *,
    summary: dict,
    timeline: dict,
    context: dict,
    workload: Path,
) -> str:
    if context.get("schema_version") != 1:
        raise EvidenceError("context does not use the AWS validation schema")
    run_ids = {
        str(payload.get("run_id", "")).strip()
        for payload in (summary, timeline, context)
    }
    if "" in run_ids or len(run_ids) != 1:
        raise EvidenceError("artifacts must record one matching non-empty run ID")
    run_id = run_ids.pop()

    expected_values = {
        "application_version": EXPECTED_APPLICATION_VERSION,
        "git_commit": EXPECTED_GIT_COMMIT,
        "cluster_version": EXPECTED_CLUSTER_VERSION,
    }
    for field, expected in expected_values.items():
        if context.get(field) != expected:
            raise EvidenceError(f"context {field.replace('_', ' ')} must be {expected}")
    expected_scope = {
        "environment": EXPECTED_ENVIRONMENT,
        "namespace": EXPECTED_NAMESPACE,
        "service": EXPECTED_SERVICE,
    }
    for field, expected in expected_scope.items():
        if context.get(field) != expected:
            raise EvidenceError(f"context {field} must be {expected}")

    k6_version = str(summary.get("k6_version", "")).strip()
    if k6_version in {"", "unknown"}:
        raise EvidenceError("k6 summary must record the executed k6 version")
    if context.get("k6_version") != k6_version:
        raise EvidenceError("context and summary k6 versions must match")
    if not re.fullmatch(
        r"sha256:[0-9a-f]{64}", str(context.get("k6_image_digest", ""))
    ):
        raise EvidenceError("context must record the immutable k6 image digest")

    image_digests = context.get("images", {})
    if any(
        not re.fullmatch(r"sha256:[0-9a-f]{64}", str(image_digests.get(name, "")))
        for name in ("backend", "frontend")
    ):
        raise EvidenceError("context must record backend and frontend image digests")

    workload_hash = hashlib.sha256(workload.read_bytes()).hexdigest()
    if context.get("workload_sha256") != workload_hash:
        raise EvidenceError(
            "context workload hash does not match the executed workload"
        )
    return run_id


def validate_timeline(
    *,
    timeline: dict,
    run_started_at: datetime,
    run_completed_at: datetime,
) -> dict:
    samples = timeline.get("samples")
    if not isinstance(samples, list) or len(samples) < STABLE_SCALE_IN_SAMPLES:
        raise EvidenceError("timeline must contain at least three samples")
    try:
        timestamps = [
            parse_timestamp(sample["timestamp"], "timeline") for sample in samples
        ]
    except (KeyError, TypeError) as error:
        raise EvidenceError("timeline contains an invalid sample") from error
    if any(
        current <= previous
        for previous, current in zip(timestamps, timestamps[1:])
    ):
        raise EvidenceError("timeline samples must be strictly chronological")
    if timestamps[0] > run_started_at:
        raise EvidenceError("timeline must begin no later than the k6 workload")
    if timestamps[-1] <= run_completed_at:
        raise EvidenceError("timeline must continue beyond k6 completion for scale-in")

    baseline = samples[0]
    baseline_replicas = int(baseline["hpa"]["current_replicas"])
    if not (
        baseline_replicas == 2
        and int(baseline["hpa"]["desired_replicas"]) == 2
        and int(baseline["deployment"]["desired_replicas"]) == 2
        and int(baseline["deployment"]["ready_replicas"]) == 2
        and int(baseline["deployment"]["available_replicas"]) == 2
        and int(baseline["pods"]["total"]) == 2
        and int(baseline["pods"]["ready"]) == 2
        and int(baseline["pods"]["restarts"]) == 0
    ):
        raise EvidenceError(
            "timeline must begin from a healthy two-replica baseline"
        )

    run_samples = [
        (timestamp, sample)
        for timestamp, sample in zip(timestamps, samples)
        if run_started_at <= timestamp <= run_completed_at
    ]
    cpu_breaches = [
        (timestamp, sample)
        for timestamp, sample in run_samples
        if int(sample["hpa"]["current_cpu_percent"])
        > int(sample["hpa"]["target_cpu_percent"])
    ]
    scale_outs = [
        (timestamp, sample)
        for timestamp, sample in run_samples
        if max(
            int(sample["hpa"]["current_replicas"]),
            int(sample["hpa"]["desired_replicas"]),
        )
        > baseline_replicas
    ]
    if not scale_outs:
        raise EvidenceError("timeline contains no HPA scale-out observation")
    if not cpu_breaches:
        raise EvidenceError("timeline contains no CPU utilization above HPA target")
    if cpu_breaches[0][0] > scale_outs[0][0]:
        raise EvidenceError(
            "HPA scale-out is not correlated with a recorded CPU breach"
        )

    final_samples = samples[-STABLE_SCALE_IN_SAMPLES:]
    final_timestamps = timestamps[-STABLE_SCALE_IN_SAMPLES:]
    minimum_spacing = EXPECTED_SAMPLE_INTERVAL_SECONDS * 0.9
    if any(
        (current - previous).total_seconds() < minimum_spacing
        for previous, current in zip(
            final_timestamps,
            final_timestamps[1:],
        )
    ):
        raise EvidenceError(
            "stable scale-in observations are closer than the capture interval"
        )
    stable_scale_in = all(
        int(sample["hpa"]["current_replicas"]) == baseline_replicas
        and int(sample["hpa"]["desired_replicas"]) == baseline_replicas
        and int(sample["deployment"]["desired_replicas"]) == baseline_replicas
        and int(sample["deployment"]["ready_replicas"]) == baseline_replicas
        and int(sample["deployment"]["available_replicas"]) == baseline_replicas
        and int(sample["pods"]["total"]) == baseline_replicas
        and int(sample["pods"]["ready"]) == baseline_replicas
        for sample in final_samples
    )
    if not stable_scale_in:
        raise EvidenceError(
            "timeline must end with three stable scale-in observations"
        )

    return {
        "baseline_replicas": baseline_replicas,
        "maximum_replicas": max(
            max(
                int(sample["hpa"]["current_replicas"]),
                int(sample["hpa"]["desired_replicas"]),
            )
            for sample in samples
        ),
        "maximum_cpu_percent": max(
            int(sample["hpa"]["current_cpu_percent"]) for sample in samples
        ),
        "maximum_pod_restarts": max(
            int(sample["pods"]["restarts"]) for sample in samples
        ),
        "samples": len(samples),
        "cpu_breach_at": cpu_breaches[0][0].isoformat(),
        "scale_out_at": scale_outs[0][0].isoformat(),
        "stable_scale_in": stable_scale_in,
        "pod_unavailability_observed": any(
            int(sample["pods"]["ready"]) < int(sample["pods"]["total"])
            for sample in samples
        ),
        "deployment_replica_shortfall_observed": any(
            int(sample["deployment"]["ready_replicas"])
            < int(sample["deployment"]["desired_replicas"])
            or int(sample["deployment"]["available_replicas"])
            < int(sample["deployment"]["desired_replicas"])
            for sample in samples
        ),
    }


def validate_requests(summary: dict) -> dict:
    observed = summary.get("observed", {})
    if int(observed.get("dropped_iterations", -1)) != 0:
        raise EvidenceError("HPA workload contains dropped iterations")
    duration_ms = finite_float(
        observed.get("test_run_duration_ms", 0),
        "k6 test-run duration",
    )
    if duration_ms < MINIMUM_RUN_DURATION_MS:
        raise EvidenceError("HPA workload must run for at least eight minutes")

    http_requests = int(observed["http_requests"])
    if http_requests <= 0:
        raise EvidenceError("HPA workload recorded no HTTP requests")
    status_200 = int(observed["status_200"])
    unexpected = int(observed["unexpected_http_statuses"])
    transport = int(observed["transport_errors"])
    invalid_hpa = int(observed["invalid_hpa_responses"])
    if min(status_200, unexpected, transport, invalid_hpa) < 0:
        raise EvidenceError("k6 request counters cannot be negative")
    if status_200 + unexpected + transport != http_requests:
        raise EvidenceError(
            "k6 status and transport counts do not match HTTP requests"
        )
    if invalid_hpa > status_200:
        raise EvidenceError("invalid HPA responses cannot exceed HTTP 200 responses")

    status_classes = observed.get("status_classes", {})
    expected_class_keys = {"transport", "2xx", "3xx", "4xx", "5xx"}
    if set(status_classes) != expected_class_keys:
        raise EvidenceError("k6 status classes are incomplete")
    class_counts = {key: int(value) for key, value in status_classes.items()}
    if min(class_counts.values()) < 0 or sum(class_counts.values()) != http_requests:
        raise EvidenceError("k6 status-class counts do not match HTTP requests")
    categorized_unexpected = (
        class_counts["2xx"]
        - status_200
        + class_counts["3xx"]
        + class_counts["4xx"]
        + class_counts["5xx"]
    )
    if (
        class_counts["transport"] != transport
        or class_counts["2xx"] < status_200
        or categorized_unexpected != unexpected
    ):
        raise EvidenceError("k6 status-class partition conflicts with request counters")

    checks_failed = int(observed["checks_failed"])
    if int(observed["checks_passed"]) + checks_failed != http_requests * 2:
        raise EvidenceError(
            "k6 response-check counts do not match the HPA profile"
        )

    http_failed_requests = unexpected + transport
    http_failure_rate = http_failed_requests / http_requests
    reported_http_failure_rate = finite_float(
        observed["http_req_failed_rate"],
        "k6 reported HTTP failure rate",
    )
    if abs(reported_http_failure_rate - http_failure_rate) > 1e-9:
        raise EvidenceError(
            "k6 reported failure rate does not match categorized HTTP failures"
        )
    failed_requests = http_failed_requests + invalid_hpa
    failure_rate = failed_requests / http_requests
    if not (
        failed_requests
        <= checks_failed
        <= (2 * http_failed_requests) + invalid_hpa
    ):
        raise EvidenceError(
            "k6 response-check failures do not match categorized failures"
        )

    latency = observed.get("latency_ms", {})
    percentile_names = ("p50", "p90", "p95", "p99")
    try:
        percentiles = [
            finite_float(latency[name], f"k6 {name} latency")
            for name in percentile_names
        ]
    except KeyError as error:
        raise EvidenceError(
            "k6 summary must record p50, p90, p95, and p99 latency"
        ) from error
    if any(value < 0 for value in percentiles) or any(
        current < previous
        for previous, current in zip(percentiles, percentiles[1:])
    ):
        raise EvidenceError("k6 latency percentiles must be non-negative and ordered")

    return {
        **observed,
        "http_failed_requests": http_failed_requests,
        "failed_requests": failed_requests,
        "http_failure_rate": http_failure_rate,
        "failure_rate": failure_rate,
    }


def load_failure_events(
    *,
    failure_log: Path,
    run_id: str,
    expected_reasons: dict[str, int],
    expected_unexpected_classes: dict[str, int],
    run_started_at: datetime,
    run_completed_at: datetime,
) -> list[dict]:
    events = []
    seen_iterations = set()
    try:
        lines = failure_log.read_text().splitlines()
    except OSError as error:
        raise EvidenceError(
            f"cannot read k6 failure log {failure_log}: {error}"
        ) from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            outer = json.loads(line)
        except json.JSONDecodeError:
            continue
        if outer.get("source") != "console":
            continue
        try:
            event = json.loads(outer.get("msg", ""))
        except (TypeError, json.JSONDecodeError):
            continue
        if event.get("event") != "hpa_request_failed":
            continue
        if event.get("run_id") != run_id:
            raise EvidenceError(
                f"failure event on line {line_number} has a mismatched run ID"
            )
        event_time = parse_timestamp(outer.get("time"), "failure log")
        if not run_started_at <= event_time <= run_completed_at:
            raise EvidenceError("failure event timestamp falls outside the k6 run")
        reason = event.get("reason")
        if reason not in {
            "transport_error",
            "unexpected_http_status",
            "invalid_hpa_response",
        }:
            raise EvidenceError("failure event has an unknown reason")
        status = int(event.get("status", 0))
        if (
            (reason == "transport_error" and status != 0)
            or (
                reason == "unexpected_http_status"
                and (status < 100 or status > 599 or status == 200)
            )
            or (reason == "invalid_hpa_response" and status != 200)
        ):
            raise EvidenceError("failure event reason conflicts with its HTTP status")
        request_id = str(event.get("request_id", ""))
        if not re.fullmatch(r"[A-Za-z0-9._:-]{0,128}", request_id):
            raise EvidenceError("failure event contains an unsafe request ID")
        vu = int(event.get("vu", 0))
        iteration = int(event.get("iteration", -1))
        if vu <= 0 or iteration < 0:
            raise EvidenceError("failure event has invalid execution identifiers")
        if iteration in seen_iterations:
            raise EvidenceError("failure events contain a duplicate iteration")
        seen_iterations.add(iteration)
        events.append(
            {
                "timestamp": event_time.isoformat(),
                "reason": reason,
                "status": status,
                "error_code": int(event.get("error_code", 0)),
                "request_id": request_id,
                "vu": vu,
                "iteration": iteration,
            }
        )
    reason_counts = Counter(event["reason"] for event in events)
    if reason_counts != Counter(expected_reasons):
        raise EvidenceError(
            "retained failure-event categories do not match categorized failures"
        )
    unexpected_class_counts = Counter(
        f"{event['status'] // 100}xx"
        for event in events
        if event["reason"] == "unexpected_http_status"
    )
    if unexpected_class_counts != Counter(expected_unexpected_classes):
        raise EvidenceError(
            "failure-event HTTP classes do not match the k6 status classes"
        )
    return events


def compile_evidence(
    *,
    k6_summary: Path,
    timeline: Path,
    context: Path,
    workload: Path,
    failure_log: Path,
) -> dict:
    summary = load_json(k6_summary)
    timeline_payload = load_json(timeline)
    context_payload = load_json(context)
    validate_profile(summary, timeline_payload)
    run_id = validate_provenance(
        summary=summary,
        timeline=timeline_payload,
        context=context_payload,
        workload=workload,
    )
    requests = validate_requests(summary)
    run_completed_at = parse_timestamp(summary.get("completed_at"), "k6 summary")
    run_started_at = run_completed_at - timedelta(
        milliseconds=float(requests["test_run_duration_ms"])
    )
    hpa = validate_timeline(
        timeline=timeline_payload,
        run_started_at=run_started_at,
        run_completed_at=run_completed_at,
    )
    failure_events = load_failure_events(
        failure_log=failure_log,
        run_id=run_id,
        expected_reasons={
            "transport_error": requests["transport_errors"],
            "unexpected_http_status": requests["unexpected_http_statuses"],
            "invalid_hpa_response": requests["invalid_hpa_responses"],
        },
        expected_unexpected_classes={
            "2xx": requests["status_classes"]["2xx"] - requests["status_200"],
            "3xx": requests["status_classes"]["3xx"],
            "4xx": requests["status_classes"]["4xx"],
            "5xx": requests["status_classes"]["5xx"],
        },
        run_started_at=run_started_at,
        run_completed_at=run_completed_at,
    )

    return {
        "schema_version": 1,
        "run_id": run_id,
        "run_window": {
            "started_at": run_started_at.isoformat(),
            "completed_at": run_completed_at.isoformat(),
        },
        "application": {
            "version": context_payload["application_version"],
            "git_commit": context_payload["git_commit"],
            "cluster_version": context_payload["cluster_version"],
            "images": context_payload["images"],
        },
        "tooling": {
            "k6_version": context_payload["k6_version"],
            "k6_image_digest": context_payload["k6_image_digest"],
        },
        "scope": {
            "environment": context_payload["environment"],
            "namespace": context_payload["namespace"],
            "service": context_payload["service"],
        },
        "requests": {
            **requests,
            "failure_events_recorded": len(failure_events),
        },
        "request_failure_events": failure_events,
        "hpa": {
            key: value
            for key, value in hpa.items()
            if key
            not in {
                "stable_scale_in",
                "pod_unavailability_observed",
                "deployment_replica_shortfall_observed",
            }
        },
        "verdict": {
            "scale_out_observed": hpa["maximum_replicas"]
            > hpa["baseline_replicas"],
            "cpu_breach_correlated": hpa["cpu_breach_at"] <= hpa["scale_out_at"],
            "stable_scale_in_observed": hpa["stable_scale_in"],
            "below_five_percent_failure_threshold": requests["failure_rate"] < 0.05,
            "below_one_percent_failure_threshold": requests["failure_rate"] < 0.01,
            "pod_unavailability_observed": hpa["pod_unavailability_observed"],
            "deployment_replica_shortfall_observed": hpa[
                "deployment_replica_shortfall_observed"
            ],
            "pod_restarts_observed": hpa["maximum_pod_restarts"] > 0,
        },
        "artifacts": {
            "k6_summary": artifact_record(k6_summary),
            "timeline": artifact_record(timeline),
            "context": artifact_record(context),
            "workload": artifact_record(workload),
            "failure_log": artifact_record(failure_log),
        },
        "limitations": [
            "This controlled run does not establish production capacity.",
            "A short HPA run does not establish long-window SLO compliance.",
            "Operator-collected context is validated for consistency, not "
            "cryptographically attested.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--k6-summary", type=Path, required=True)
    parser.add_argument("--timeline", type=Path, required=True)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--workload", type=Path, required=True)
    parser.add_argument("--failure-log", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        evidence = compile_evidence(
            k6_summary=args.k6_summary,
            timeline=args.timeline,
            context=args.context,
            workload=args.workload,
            failure_log=args.failure_log,
        )
        write_new_json(args.output, evidence)
    except (EvidenceError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(f"HPA evidence written to {args.output}")


if __name__ == "__main__":
    main()
