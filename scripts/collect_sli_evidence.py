#!/usr/bin/env python3
"""Collect a sanitized, reproducible snapshot of the CloudOps SLI pipeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen


RULE_TO_FIELD = {
    "cloudops:sli_eligible_requests:rate5m": "eligible_requests_per_second",
    "cloudops:sli_availability:ratio_rate5m": "availability_ratio",
    "cloudops:sli_latency_le_500ms:ratio_rate5m": "latency_le_500ms_ratio",
}
K6_PROFILE_ID = "cloudops-read-only-sli-v1"
MINIMUM_TRAFFIC_DURATION_SECONDS = 300
MAXIMUM_SUMMARY_AGE_SECONDS = 120
DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")


class EvidenceError(RuntimeError):
    """Raised when Prometheus cannot support a credible evidence record."""


class PrometheusClient:
    def __init__(self, base_url: str, timeout_seconds: float = 10) -> None:
        parsed_url = urlparse(base_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("Prometheus URL must be an absolute HTTP(S) URL")
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def get(self, path: str, **parameters: str) -> dict:
        query_string = f"?{urlencode(parameters)}" if parameters else ""
        url = f"{self.base_url}{path}{query_string}"
        try:
            with urlopen(url, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            message = f"Prometheus request failed for {path}: {error}"
            raise EvidenceError(message) from error
        if payload.get("status") != "success" or "data" not in payload:
            raise EvidenceError(
                f"Prometheus returned an unsuccessful response for {path}"
            )
        return payload["data"]


def scoped_query(rule_name: str, namespace: str, service: str) -> str:
    return (
        f"{rule_name}"
        f"{{namespace={json.dumps(namespace)},service={json.dumps(service)}}}"
    )


def collect_targets(client: PrometheusClient, namespace: str, service: str) -> dict:
    active_targets = client.get("/api/v1/targets", state="active").get(
        "activeTargets", []
    )
    matches = [
        target
        for target in active_targets
        if target.get("labels", {}).get("namespace") == namespace
        and target.get("labels", {}).get("service") == service
    ]
    if not matches or any(target.get("health") != "up" for target in matches):
        raise EvidenceError(
            f"expected all matching scrape targets to be healthy for "
            f"{namespace}/{service}"
        )
    return {
        "matched": len(matches),
        "healthy": len(matches),
        "all_healthy": True,
        "items": [
            {
                "endpoint": target.get("labels", {}).get("endpoint"),
                "job": target.get("labels", {}).get("job"),
                "scrape_pool": target.get("scrapePool"),
                "last_scrape": target.get("lastScrape"),
                "last_error": target.get("lastError", ""),
            }
            for target in matches
        ],
    }


def collect_rules(client: PrometheusClient, namespace: str, service: str) -> dict:
    groups = client.get("/api/v1/rules", type="record").get("groups", [])
    expected_scope = (f'namespace="{namespace}"', f'service="{service}"')
    matches: dict[str, list[dict]] = {name: [] for name in RULE_TO_FIELD}
    for group in groups:
        for rule in group.get("rules", []):
            name = rule.get("name")
            query = rule.get("query", "")
            has_expected_scope = all(label in query for label in expected_scope)
            if name in RULE_TO_FIELD and has_expected_scope:
                matches[name].append(
                    {
                        "health": rule.get("health"),
                        "last_error": rule.get("lastError", ""),
                        "group": group.get("name"),
                        "last_evaluation": group.get("lastEvaluation"),
                        "evaluation_time_seconds": group.get("evaluationTime"),
                    }
                )
    missing = sorted(name for name, rules in matches.items() if not rules)
    if missing:
        raise EvidenceError("missing scoped recording rules: " + ", ".join(missing))
    duplicates = sorted(name for name, rules in matches.items() if len(rules) != 1)
    if duplicates:
        raise EvidenceError(
            "duplicate scoped recording rules: " + ", ".join(duplicates)
        )
    selected = {name: rules[0] for name, rules in matches.items()}
    unhealthy = [name for name, rule in selected.items() if rule["health"] != "ok"]
    if unhealthy:
        raise EvidenceError("unhealthy recording rules: " + ", ".join(unhealthy))
    return selected


def collect_slis(
    client: PrometheusClient,
    namespace: str,
    service: str,
    query_time: str,
) -> dict:
    slis: dict[str, float | int] = {}
    query_timestamps: dict[str, float | int] = {}
    query_results: dict[str, dict] = {}
    for rule_name, field_name in RULE_TO_FIELD.items():
        data = client.get(
            "/api/v1/query",
            query=scoped_query(rule_name, namespace, service),
            time=query_time,
        )
        results = data.get("result", [])
        if data.get("resultType") != "vector" or len(results) != 1:
            raise EvidenceError(f"{rule_name} must return exactly one scoped series")
        timestamp, raw_value = results[0].get("value", [None, None])
        try:
            value = float(raw_value)
            query_timestamp = float(timestamp)
        except (TypeError, ValueError) as error:
            raise EvidenceError(
                f"{rule_name} returned a non-numeric value or timestamp"
            ) from error
        metric = results[0].get("metric", {})
        if (
            metric.get("namespace") != namespace
            or metric.get("service") != service
        ):
            raise EvidenceError(f"{rule_name} returned a series outside the scope")
        if not math.isfinite(value):
            raise EvidenceError(
                f"{rule_name} must have a finite value; run eligible traffic first"
            )
        if field_name == "eligible_requests_per_second" and value < 0:
            raise EvidenceError(f"{rule_name} returned a negative request rate")
        if field_name != "eligible_requests_per_second" and not 0 <= value <= 1:
            raise EvidenceError(f"{rule_name} returned a ratio outside [0, 1]")
        slis[field_name] = value
        query_timestamps[field_name] = query_timestamp
        query_results[field_name] = {
            "promql": scoped_query(rule_name, namespace, service),
            "query_at": query_time,
            "metric": metric,
            "timestamp": query_timestamp,
            "raw_value": raw_value,
        }
    slis["query_timestamps"] = query_timestamps
    slis["query_results"] = query_results
    return slis


def parse_duration_seconds(value: str) -> float:
    position = 0
    total_seconds = 0.0
    unit_seconds = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
    for match in DURATION_PART.finditer(value):
        if match.start() != position:
            raise EvidenceError("k6 summary contains an invalid configured duration")
        total_seconds += float(match.group(1)) * unit_seconds[match.group(2)]
        position = match.end()
    if position != len(value) or total_seconds <= 0:
        raise EvidenceError("k6 summary contains an invalid configured duration")
    return total_seconds


def load_traffic_run(
    *,
    k6_summary: Path,
    traffic_profile: Path,
    collected_at: datetime,
) -> dict:
    if not k6_summary.is_file():
        raise ValueError(f"k6 summary does not exist: {k6_summary}")
    try:
        summary = json.loads(k6_summary.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceError(f"cannot read k6 summary: {error}") from error
    if summary.get("schema_version") != 1 or summary.get("profile_id") != K6_PROFILE_ID:
        raise EvidenceError("k6 summary does not use the CloudOps SLI evidence profile")
    if summary.get("k6_version") in {None, "", "unknown"}:
        raise EvidenceError("k6 summary must record the executed k6 version")

    observed = summary.get("observed", {})
    configured = summary.get("configured", {})
    try:
        duration_seconds = float(observed["test_run_duration_ms"]) / 1000
        http_requests = int(observed["http_requests"])
        checks_passed = int(observed["checks_passed"])
        checks_failed = int(observed["checks_failed"])
        dropped_iterations = int(observed["dropped_iterations"])
        request_rate = int(configured["request_rate_per_second"])
        configured_duration = configured["duration"]
    except (KeyError, TypeError, ValueError) as error:
        raise EvidenceError("k6 summary contains invalid run metadata") from error
    if duration_seconds < MINIMUM_TRAFFIC_DURATION_SECONDS:
        raise EvidenceError("k6 evidence traffic must cover at least five minutes")
    if http_requests <= 0:
        raise EvidenceError("k6 evidence traffic recorded no HTTP requests")
    if checks_passed + checks_failed != http_requests:
        raise EvidenceError("k6 request and response-check counts do not match")
    if dropped_iterations != 0:
        raise EvidenceError("k6 evidence traffic contains dropped iterations")
    if (
        request_rate <= 0
        or not isinstance(configured_duration, str)
        or not configured_duration.strip()
    ):
        raise EvidenceError("k6 summary contains an invalid traffic configuration")
    configured_duration_seconds = parse_duration_seconds(configured_duration)
    if configured_duration_seconds < MINIMUM_TRAFFIC_DURATION_SECONDS:
        raise EvidenceError(
            "configured k6 traffic must cover at least five minutes"
        )
    if duration_seconds + 1 < configured_duration_seconds:
        raise EvidenceError("observed k6 duration is shorter than configured")

    try:
        completed_at = datetime.fromisoformat(
            str(summary["completed_at"]).replace("Z", "+00:00")
        )
    except (KeyError, ValueError) as error:
        raise EvidenceError("k6 summary has an invalid completion timestamp") from error
    if completed_at.tzinfo is None:
        raise EvidenceError("k6 completion timestamp must include a timezone")
    age_seconds = (collected_at - completed_at).total_seconds()
    if age_seconds < -60 or age_seconds > MAXIMUM_SUMMARY_AGE_SECONDS:
        raise EvidenceError("k6 summary is outside the evidence collection time window")

    return {
        "profile": {
            "path": traffic_profile.name,
            "sha256": hashlib.sha256(traffic_profile.read_bytes()).hexdigest(),
        },
        "summary": {
            "path": k6_summary.name,
            "sha256": hashlib.sha256(k6_summary.read_bytes()).hexdigest(),
        },
        "profile_id": summary["profile_id"],
        "k6_version": summary["k6_version"],
        "configured": configured,
        "observed": {
            **observed,
            "request_rate_per_second": http_requests / duration_seconds,
        },
        "started_at": (
            completed_at - timedelta(seconds=duration_seconds)
        ).isoformat(),
        "completed_at": completed_at.isoformat(),
    }


def collect_evidence(
    *,
    client: PrometheusClient,
    environment: str,
    application_version: str,
    namespace: str,
    service: str,
    traffic_profile: Path,
    k6_summary: Path,
) -> dict:
    if not environment.strip():
        raise ValueError("environment must not be empty")
    if not application_version.strip():
        raise ValueError("application version must not be empty")
    if not traffic_profile.is_file():
        raise ValueError(f"traffic profile does not exist: {traffic_profile}")

    collected_at = datetime.now(UTC)
    traffic_run = load_traffic_run(
        k6_summary=k6_summary,
        traffic_profile=traffic_profile,
        collected_at=collected_at,
    )
    build_info = client.get("/api/v1/status/buildinfo")
    slis = collect_slis(
        client,
        namespace,
        service,
        query_time=traffic_run["completed_at"],
    )
    query_timestamps = [
        float(value) for value in slis["query_timestamps"].values()
    ]
    earliest_query = min(query_timestamps)
    latest_query = max(query_timestamps)
    traffic_started_at = datetime.fromisoformat(traffic_run["started_at"]).timestamp()
    traffic_completed_at = datetime.fromisoformat(
        traffic_run["completed_at"]
    ).timestamp()
    if earliest_query < traffic_started_at + MINIMUM_TRAFFIC_DURATION_SECONDS:
        raise EvidenceError(
            "Prometheus samples do not cover a full five-minute traffic window"
        )
    if latest_query > traffic_completed_at + 1:
        raise EvidenceError("Prometheus samples postdate the requested evidence time")
    return {
        "schema_version": 1,
        "collected_at": collected_at.isoformat(),
        "environment": environment,
        "application_version": application_version,
        "scope": {"namespace": namespace, "service": service},
        "traffic_run": traffic_run,
        "prometheus": {
            "version": build_info.get("version"),
            "revision": build_info.get("revision"),
        },
        "targets": collect_targets(client, namespace, service),
        "rules": collect_rules(client, namespace, service),
        "slis": slis,
        "verdict": {
            "pipeline_validated": True,
            "traffic_run_recorded": True,
            "claim": "Contemporaneous five-minute operational SLI evidence",
            "limitations": [
                "This snapshot does not prove long-window SLO compliance.",
                "SLIs aggregate all eligible service traffic in the window.",
                "Concurrent traffic cannot be separated from the recorded k6 run.",
                "Application version is operator-supplied; retain rollout evidence.",
            ],
        },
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
        message = f"refusing to overwrite existing evidence: {path}"
        raise EvidenceError(message) from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prometheus-url", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--application-version", required=True)
    parser.add_argument("--namespace", default="cloudops")
    parser.add_argument("--service", default="backend")
    parser.add_argument("--traffic-profile", type=Path, required=True)
    parser.add_argument("--k6-summary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout-seconds", type=float, default=10)
    args = parser.parse_args()

    try:
        evidence = collect_evidence(
            client=PrometheusClient(
                args.prometheus_url, timeout_seconds=args.timeout_seconds
            ),
            environment=args.environment,
            application_version=args.application_version,
            namespace=args.namespace,
            service=args.service,
            traffic_profile=args.traffic_profile,
            k6_summary=args.k6_summary,
        )
        write_new_json(args.output, evidence)
    except (EvidenceError, ValueError) as error:
        parser.error(str(error))

    print(f"SLI pipeline evidence written to {args.output}")
    print(json.dumps(evidence["slis"], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
