#!/usr/bin/env python3
"""Capture a normalized Kubernetes HPA timeline until interrupted."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from compile_hpa_evidence import EvidenceError, write_new_json


def nested_value(payload: dict, *path: str, default=None):
    current = payload
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def snapshot_from_payloads(
    *,
    hpa: dict,
    deployment: dict,
    pods: dict,
    captured_at: str,
) -> dict:
    current_cpu = nested_value(
        hpa,
        "status",
        "currentMetrics",
        default=[],
    )
    target_metrics = nested_value(hpa, "spec", "metrics", default=[])
    try:
        current_cpu_percent = current_cpu[0]["resource"]["current"][
            "averageUtilization"
        ]
        target_cpu_percent = target_metrics[0]["resource"]["target"][
            "averageUtilization"
        ]
    except (IndexError, KeyError, TypeError) as error:
        raise EvidenceError("HPA CPU utilization metrics are not available") from error

    pod_items = pods.get("items", [])
    ready_pods = 0
    restarts = 0
    for pod in pod_items:
        container_statuses = nested_value(
            pod, "status", "containerStatuses", default=[]
        )
        if container_statuses and all(
            bool(status.get("ready")) for status in container_statuses
        ):
            ready_pods += 1
        restarts += sum(
            int(status.get("restartCount", 0)) for status in container_statuses
        )

    return {
        "timestamp": captured_at,
        "hpa": {
            "current_replicas": int(
                nested_value(hpa, "status", "currentReplicas", default=0)
            ),
            "desired_replicas": int(
                nested_value(hpa, "status", "desiredReplicas", default=0)
            ),
            "current_cpu_percent": int(current_cpu_percent),
            "target_cpu_percent": int(target_cpu_percent),
        },
        "deployment": {
            "desired_replicas": int(
                nested_value(deployment, "spec", "replicas", default=0)
            ),
            "ready_replicas": int(
                nested_value(deployment, "status", "readyReplicas", default=0)
            ),
            "available_replicas": int(
                nested_value(
                    deployment, "status", "availableReplicas", default=0
                )
            ),
        },
        "pods": {
            "total": len(pod_items),
            "ready": ready_pods,
            "restarts": restarts,
        },
    }


def kubectl_json(*arguments: str) -> dict:
    result = subprocess.run(
        ["kubectl", *arguments, "-o", "json"],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise EvidenceError("kubectl returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise EvidenceError("kubectl JSON must contain an object")
    return payload


def capture_sample(args: argparse.Namespace) -> dict:
    return snapshot_from_payloads(
        hpa=kubectl_json(
            "get", "hpa", args.hpa, "--namespace", args.namespace
        ),
        deployment=kubectl_json(
            "get",
            "deployment",
            args.deployment,
            "--namespace",
            args.namespace,
        ),
        pods=kubectl_json(
            "get",
            "pods",
            "--selector",
            args.pod_selector,
            "--namespace",
            args.namespace,
        ),
        captured_at=datetime.now(UTC).isoformat(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default="cloudops")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--hpa", required=True)
    parser.add_argument("--deployment", required=True)
    parser.add_argument("--pod-selector", required=True)
    parser.add_argument("--interval-seconds", type=float, default=15)
    parser.add_argument("--max-duration-seconds", type=float, default=1800)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.interval_seconds <= 0 or args.max_duration_seconds <= 0:
        parser.error("capture intervals and duration must be positive")
    if args.output.exists():
        parser.error(f"refusing to overwrite existing timeline: {args.output}")

    samples = []
    started = time.monotonic()
    try:
        while time.monotonic() - started < args.max_duration_seconds:
            sample = capture_sample(args)
            samples.append(sample)
            print(
                json.dumps(
                    {
                        "timestamp": sample["timestamp"],
                        "replicas": sample["hpa"]["current_replicas"],
                        "cpu_percent": sample["hpa"]["current_cpu_percent"],
                        "ready_pods": sample["pods"]["ready"],
                        "pod_restarts": sample["pods"]["restarts"],
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            time.sleep(args.interval_seconds)
    except KeyboardInterrupt:
        pass
    except (EvidenceError, subprocess.CalledProcessError) as error:
        parser.error(str(error))

    timeline = {
        "schema_version": 1,
        "profile_id": "cloudops-hpa-timeline-v1",
        "run_id": args.run_id,
        "sample_interval_seconds": args.interval_seconds,
        "samples": samples,
    }
    try:
        write_new_json(args.output, timeline)
    except EvidenceError as error:
        parser.error(str(error))
    print(f"HPA timeline written to {args.output}")


if __name__ == "__main__":
    main()
