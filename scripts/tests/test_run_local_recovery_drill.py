from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_local_recovery_drill import DrillError, run_recovery_drill  # noqa: E402


class FakeRunner:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> None:
        self.commands.append(command)


def clock(*offsets: int):
    started = datetime(2026, 7, 25, 17, 0, tzinfo=UTC)
    values = iter(started + timedelta(seconds=offset) for offset in offsets)
    return lambda: next(values)


def test_drill_records_database_failure_and_recovery() -> None:
    responses = iter(
        [
            ("/live", 200),
            ("/ready", 200),
            ("/live", 200),
            ("/ready", 503),
            ("/ready", 503),
            ("/ready", 200),
            ("/live", 200),
        ]
    )

    def probe(path: str) -> int:
        expected_path, status = next(responses)
        assert path == expected_path
        return status

    runner = FakeRunner()
    result = run_recovery_drill(
        compose_file=Path("docker-compose.prod.yml"),
        base_url="http://localhost:8080/api",
        timeout_seconds=30,
        poll_interval_seconds=0,
        runner=runner,
        probe=probe,
        now=clock(0, 1, 2, 4, 5),
        sleep=lambda _: None,
    )

    assert result["scope"] == "local-docker-compose"
    assert result["failure"]["liveness_status"] == 200
    assert result["failure"]["readiness_status"] == 503
    assert result["recovery"]["readiness_status"] == 200
    assert result["recovery"]["recovery_seconds"] == 3
    assert [command[-2:] for command in runner.commands] == [
        ["stop", "db"],
        ["start", "db"],
    ]


def test_drill_restores_database_when_failure_probe_never_converges() -> None:
    responses = iter(
        [
            ("/live", 200),
            ("/ready", 200),
            ("/live", 503),
        ]
    )

    def probe(path: str) -> int:
        expected_path, status = next(responses)
        assert path == expected_path
        return status

    runner = FakeRunner()
    with pytest.raises(DrillError, match="liveness"):
        run_recovery_drill(
            compose_file=Path("docker-compose.prod.yml"),
            base_url="http://localhost:8080/api",
            timeout_seconds=0,
            poll_interval_seconds=0,
            runner=runner,
            probe=probe,
            now=clock(0, 1, 2),
            sleep=lambda _: None,
        )

    assert runner.commands[-1][-2:] == ["start", "db"]
