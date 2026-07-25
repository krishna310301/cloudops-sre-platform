#!/usr/bin/env python3
"""Compile sanitized HPA validation artifacts into one evidence record."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path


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


def compile_evidence(
    *,
    k6_summary: Path,
    timeline: Path,
    context: Path,
    workload: Path,
) -> dict:
    summary = load_json(k6_summary)
    timeline_payload = load_json(timeline)
    context_payload = load_json(context)
    if (
        summary.get("schema_version") != 1
        or summary.get("profile_id") != "cloudops-hpa-v2"
    ):
        raise EvidenceError("k6 summary does not use the CloudOps HPA profile")
    if summary.get("k6_version") in {None, "", "unknown"}:
        raise EvidenceError("k6 summary must record the executed k6 version")
    configured = summary.get("configured", {})
    if configured.get("smoke_test") is not False or not configured.get("stages"):
        raise EvidenceError("k6 summary must represent the full HPA workload")
    if configured.get("target_path") != "/api/demo/cpu":
        raise EvidenceError("HPA workload must target the bounded CPU endpoint")
    if (
        timeline_payload.get("schema_version") != 1
        or timeline_payload.get("profile_id") != "cloudops-hpa-timeline-v1"
    ):
        raise EvidenceError(
            "timeline does not use the CloudOps HPA timeline profile"
        )
    if not str(context_payload.get("application_version", "")).strip():
        raise EvidenceError("context must record the application version")
    if not str(context_payload.get("cluster_version", "")).strip():
        raise EvidenceError("context must record the cluster version")
    image_digests = context_payload.get("images", {})
    if any(
        not re.fullmatch(r"sha256:[0-9a-f]{64}", str(image_digests.get(name, "")))
        for name in ("backend", "frontend")
    ):
        raise EvidenceError("context must record backend and frontend image digests")
    samples = timeline_payload["samples"]
    observed = summary["observed"]
    if int(observed.get("dropped_iterations", -1)) != 0:
        raise EvidenceError("HPA workload contains dropped iterations")
    if float(observed.get("test_run_duration_ms", 0)) < 480_000:
        raise EvidenceError("HPA workload must run for at least eight minutes")
    try:
        timestamps = [
            datetime.fromisoformat(str(sample["timestamp"]).replace("Z", "+00:00"))
            for sample in samples
        ]
    except (KeyError, ValueError) as error:
        raise EvidenceError("timeline contains an invalid timestamp") from error
    if any(
        current <= previous
        for previous, current in zip(timestamps, timestamps[1:])
    ):
        raise EvidenceError("timeline samples must be strictly chronological")

    baseline_replicas = int(samples[0]["hpa"]["current_replicas"])
    baseline = samples[0]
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
    maximum_replicas = max(
        int(sample["hpa"]["current_replicas"]) for sample in samples
    )
    maximum_cpu_percent = max(
        int(sample["hpa"]["current_cpu_percent"]) for sample in samples
    )
    maximum_pod_restarts = max(
        int(sample["pods"]["restarts"]) for sample in samples
    )
    pod_unavailability_observed = any(
        int(sample["pods"]["ready"]) < int(sample["pods"]["total"])
        for sample in samples
    )
    final_samples = samples[-3:]
    stable_scale_in = len(final_samples) == 3 and all(
        int(sample["hpa"]["current_replicas"]) == baseline_replicas
        and int(sample["deployment"]["ready_replicas"]) == baseline_replicas
        and int(sample["pods"]["ready"]) == baseline_replicas
        for sample in final_samples
    )
    if maximum_replicas <= baseline_replicas:
        raise EvidenceError("timeline contains no HPA scale-out observation")
    if not stable_scale_in:
        raise EvidenceError(
            "timeline must end with three stable scale-in observations"
        )

    http_requests = int(observed["http_requests"])
    if http_requests <= 0:
        raise EvidenceError("HPA workload recorded no HTTP requests")
    failed_requests = int(observed["unexpected_http_statuses"]) + int(
        observed["transport_errors"]
    )
    if (
        int(observed["status_200"])
        + int(observed["unexpected_http_statuses"])
        + int(observed["transport_errors"])
        != http_requests
    ):
        raise EvidenceError(
            "k6 status and transport counts do not match HTTP requests"
        )
    if (
        int(observed["checks_passed"]) + int(observed["checks_failed"])
        != http_requests * 2
    ):
        raise EvidenceError(
            "k6 response-check counts do not match the HPA profile"
        )
    failure_rate = failed_requests / http_requests
    if abs(float(observed["http_req_failed_rate"]) - failure_rate) > 1e-9:
        raise EvidenceError(
            "k6 reported failure rate does not match categorized failures"
        )

    return {
        "schema_version": 1,
        "application": {
            "version": context_payload["application_version"],
            "git_commit": context_payload["git_commit"],
            "cluster_version": context_payload["cluster_version"],
            "images": context_payload["images"],
        },
        "scope": {
            "environment": context_payload["environment"],
            "namespace": context_payload["namespace"],
            "service": context_payload["service"],
        },
        "requests": {
            **observed,
            "failed_requests": failed_requests,
            "failure_rate": failure_rate,
        },
        "hpa": {
            "baseline_replicas": baseline_replicas,
            "maximum_replicas": maximum_replicas,
            "maximum_cpu_percent": maximum_cpu_percent,
            "maximum_pod_restarts": maximum_pod_restarts,
            "samples": len(samples),
        },
        "verdict": {
            "scale_out_observed": maximum_replicas > baseline_replicas,
            "stable_scale_in_observed": stable_scale_in,
            "below_five_percent_failure_threshold": failure_rate < 0.05,
            "below_one_percent_failure_threshold": failure_rate < 0.01,
            "pod_unavailability_observed": pod_unavailability_observed,
            "pod_restarts_observed": maximum_pod_restarts > 0,
        },
        "artifacts": {
            "k6_summary": artifact_record(k6_summary),
            "timeline": artifact_record(timeline),
            "context": artifact_record(context),
            "workload": artifact_record(workload),
        },
        "limitations": [
            "This controlled run does not establish production capacity.",
            "A short HPA run does not establish long-window SLO compliance.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--k6-summary", type=Path, required=True)
    parser.add_argument("--timeline", type=Path, required=True)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--workload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        evidence = compile_evidence(
            k6_summary=args.k6_summary,
            timeline=args.timeline,
            context=args.context,
            workload=args.workload,
        )
        write_new_json(args.output, evidence)
    except (EvidenceError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(f"HPA evidence written to {args.output}")


if __name__ == "__main__":
    main()
