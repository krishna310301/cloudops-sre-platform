#!/usr/bin/env python3
"""Validate the Helm observability overlay contract without cluster access."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


RESOURCE_KIND = re.compile(r"^kind:\s*(\S+)\s*$", re.MULTILINE)
RECORDING_RULES = {
    "cloudops:sli_eligible_requests:rate5m",
    "cloudops:sli_availability:ratio_rate5m",
    "cloudops:sli_availability:ratio_rate30m",
    "cloudops:sli_availability:ratio_rate1h",
    "cloudops:sli_availability:ratio_rate6h",
    "cloudops:sli_latency_le_500ms:ratio_rate5m",
}
ALERT_RULES = {
    "CloudOpsAvailabilityBudgetBurnFast",
    "CloudOpsAvailabilityBudgetBurnSlow",
}


def parse_documents(path: Path) -> list[tuple[str, str]]:
    documents: list[tuple[str, str]] = []
    for document in re.split(r"^---\s*$", path.read_text(), flags=re.MULTILINE):
        match = RESOURCE_KIND.search(document)
        if match:
            documents.append((match.group(1), document))
    return documents


def one_document(
    documents: list[tuple[str, str]], kind: str, source: Path
) -> str:
    matches = [document for resource_kind, document in documents if resource_kind == kind]
    if len(matches) != 1:
        raise ValueError(f"{source} must contain exactly one {kind}; found {len(matches)}")
    return matches[0]


def require(document: str, pattern: str, description: str) -> None:
    if not re.search(pattern, document, flags=re.MULTILINE):
        raise ValueError(f"missing {description}")


def rule_blocks(document: str) -> tuple[dict[str, str], dict[str, str]]:
    blocks = re.findall(
        r"(?ms)^\s{6}- (?:expr:\s*\||alert:\s*\S+)\n.*?"
        r"(?=^\s{6}- (?:expr:\s*\||alert:\s*\S+)|\Z)",
        document,
    )
    recording_rules: dict[str, str] = {}
    alert_rules: dict[str, str] = {}
    for block in blocks:
        record_match = re.search(r"^\s+record:\s*(\S+)\s*$", block, re.MULTILINE)
        alert_match = re.search(r"^\s+-\s+alert:\s*(\S+)\s*$", block, re.MULTILINE)
        if record_match:
            recording_rules[record_match.group(1)] = block
        elif alert_match:
            alert_rules[alert_match.group(1)] = block
        else:
            raise ValueError(
                "rendered PrometheusRule contains a rule without a record or alert name"
            )
    return recording_rules, alert_rules


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_manifest", type=Path)
    parser.add_argument("observability_manifest", type=Path)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--service", required=True)
    parser.add_argument("--prometheus-release", required=True)
    args = parser.parse_args()

    base_documents = parse_documents(args.base_manifest)
    forbidden = {
        kind for kind, _ in base_documents if kind in {"ServiceMonitor", "PrometheusRule"}
    }
    if forbidden:
        raise ValueError(
            "base chart must not render Prometheus Operator resources: "
            + ", ".join(sorted(forbidden))
        )

    observability_documents = parse_documents(args.observability_manifest)
    service_monitor = one_document(
        observability_documents, "ServiceMonitor", args.observability_manifest
    )
    prometheus_rule = one_document(
        observability_documents, "PrometheusRule", args.observability_manifest
    )

    require(service_monitor, r"^\s+path:\s*/metrics\s*$", "ServiceMonitor /metrics path")
    require(service_monitor, r"^\s+port:\s*http\s*$", "ServiceMonitor http port")
    require(
        service_monitor,
        rf"^\s+release:\s*{re.escape(args.prometheus_release)}\s*$",
        "ServiceMonitor Prometheus release discovery label",
    )
    require(
        prometheus_rule,
        rf"^\s+release:\s*{re.escape(args.prometheus_release)}\s*$",
        "PrometheusRule Prometheus release discovery label",
    )

    rendered_rules, rendered_alerts = rule_blocks(prometheus_rule)
    if set(rendered_rules) != RECORDING_RULES:
        raise ValueError(
            "rendered recording rules differ from the expected set: "
            + ", ".join(sorted(rendered_rules))
        )
    if set(rendered_alerts) != ALERT_RULES:
        raise ValueError(
            "rendered alert rules differ from the expected set: "
            + ", ".join(sorted(rendered_alerts))
        )
    for rule_name, rule_block in rendered_rules.items():
        require(
            rule_block,
            rf'namespace="{re.escape(args.namespace)}"',
            f"namespace selector in {rule_name}",
        )
        require(
            rule_block,
            rf'service="{re.escape(args.service)}"',
            f"backend service selector in {rule_name}",
        )
        require(
            rule_block,
            rf"^\s+namespace:\s*{re.escape(args.namespace)}\s*$",
            f"output namespace label in {rule_name}",
        )
        require(
            rule_block,
            rf"^\s+service:\s*{re.escape(args.service)}\s*$",
            f"output service label in {rule_name}",
        )
    for alert_name, alert_block in rendered_alerts.items():
        require(
            alert_block,
            r"\bon\(namespace,\s*service\)",
            f"namespace/service vector matching in {alert_name}",
        )
        require(
            alert_block,
            r"^\s+slo:\s+availability\s*$",
            f"availability SLO label in {alert_name}",
        )
        require(
            alert_block,
            r'^\s+slo_target:\s+"?0\.999"?\s*$',
            f"SLO target label in {alert_name}",
        )
        require(
            alert_block,
            r"^\s+runbook_url:\s+https://",
            f"runbook URL in {alert_name}",
        )
    if "__CLOUDOPS_" in prometheus_rule:
        raise ValueError("PrometheusRule contains an unresolved template placeholder")

    print("Observability manifest contract validated")


if __name__ == "__main__":
    main()
