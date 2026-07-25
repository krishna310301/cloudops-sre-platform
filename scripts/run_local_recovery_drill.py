#!/usr/bin/env python3
"""Exercise database-aware readiness and record local recovery evidence."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


class DrillError(RuntimeError):
    """Raised when the recovery contract cannot be demonstrated."""


def run_command(command: list[str]) -> None:
    subprocess.run(command, check=True)


def http_probe(base_url: str, timeout_seconds: float) -> Callable[[str], int]:
    def probe(path: str) -> int:
        try:
            with urlopen(
                f"{base_url.rstrip('/')}{path}",
                timeout=timeout_seconds,
            ) as response:
                return response.status
        except HTTPError as error:
            return error.code
        except (URLError, TimeoutError) as error:
            raise DrillError(f"probe failed for {path}: {error}") from error

    return probe


def wait_for_status(
    *,
    path: str,
    expected_status: int,
    timeout_seconds: float,
    poll_interval_seconds: float,
    probe: Callable[[str], int],
    sleep: Callable[[float], None],
) -> int:
    deadline = time.monotonic() + timeout_seconds
    while True:
        status = probe(path)
        if status == expected_status:
            return status
        if time.monotonic() >= deadline:
            probe_name = {"/live": "liveness", "/ready": "readiness"}.get(path, path)
            raise DrillError(
                f"{probe_name} probe {path} did not return {expected_status} within "
                f"{timeout_seconds:g} seconds; last status was {status}"
            )
        sleep(poll_interval_seconds)


def run_recovery_drill(
    *,
    compose_file: Path,
    base_url: str,
    timeout_seconds: float,
    poll_interval_seconds: float,
    runner: Callable[[list[str]], None] = run_command,
    probe: Callable[[str], int] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    if not compose_file.is_file():
        raise ValueError(f"compose file does not exist: {compose_file}")
    if timeout_seconds < 0 or poll_interval_seconds < 0:
        raise ValueError("timeouts must be non-negative")

    selected_probe = probe or http_probe(
        base_url,
        timeout_seconds=max(1, min(timeout_seconds, 10)),
    )
    command_prefix = ["docker", "compose", "--file", str(compose_file)]
    started_at = now()

    initial_liveness = selected_probe("/live")
    initial_readiness = selected_probe("/ready")
    if initial_liveness != 200 or initial_readiness != 200:
        raise DrillError(
            "initial state must have liveness=200 and readiness=200; "
            f"observed liveness={initial_liveness}, readiness={initial_readiness}"
        )

    database_stopped = False
    database_restarted = False
    try:
        runner([*command_prefix, "stop", "db"])
        database_stopped = True

        failure_liveness = wait_for_status(
            path="/live",
            expected_status=200,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
            probe=selected_probe,
            sleep=sleep,
        )
        failure_readiness = wait_for_status(
            path="/ready",
            expected_status=503,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
            probe=selected_probe,
            sleep=sleep,
        )
        failure_detected_at = now()

        runner([*command_prefix, "start", "db"])
        database_restarted = True
        recovery_started_at = now()

        recovered_readiness = wait_for_status(
            path="/ready",
            expected_status=200,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
            probe=selected_probe,
            sleep=sleep,
        )
        recovered_liveness = wait_for_status(
            path="/live",
            expected_status=200,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
            probe=selected_probe,
            sleep=sleep,
        )
        recovered_at = now()
    finally:
        if database_stopped and not database_restarted:
            runner([*command_prefix, "start", "db"])

    completed_at = now()
    return {
        "schema_version": 1,
        "scope": "local-docker-compose",
        "fault": "postgres-container-stopped",
        "base_url": base_url,
        "started_at": started_at.isoformat(),
        "initial": {
            "liveness_status": initial_liveness,
            "readiness_status": initial_readiness,
        },
        "failure": {
            "detected_at": failure_detected_at.isoformat(),
            "liveness_status": failure_liveness,
            "readiness_status": failure_readiness,
        },
        "recovery": {
            "started_at": recovery_started_at.isoformat(),
            "completed_at": recovered_at.isoformat(),
            "liveness_status": recovered_liveness,
            "readiness_status": recovered_readiness,
            "recovery_seconds": (
                recovered_at - failure_detected_at
            ).total_seconds(),
        },
        "completed_at": completed_at.isoformat(),
        "claim_boundary": (
            "This drill validates local application health semantics and database "
            "reconnection. It is not evidence of EKS or RDS recovery."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compose-file",
        type=Path,
        default=Path("docker-compose.prod.yml"),
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8080/api",
    )
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--poll-interval-seconds", type=float, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    evidence = run_recovery_drill(
        compose_file=args.compose_file,
        base_url=args.base_url,
        timeout_seconds=args.timeout_seconds,
        poll_interval_seconds=args.poll_interval_seconds,
    )
    payload = json.dumps(evidence, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as output_file:
            output_file.write(payload)
    print(payload, end="")


if __name__ == "__main__":
    main()
