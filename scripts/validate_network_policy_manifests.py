#!/usr/bin/env python3
"""Validate the rendered Helm test-pod NetworkPolicy contract."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


def parse_documents(path: Path) -> list[str]:
    return [
        document
        for document in re.split(r"^---\s*$", path.read_text(), flags=re.MULTILINE)
        if re.search(r"^kind:\s*\S+\s*$", document, flags=re.MULTILINE)
    ]


def one_document(documents: list[str], kind: str, name_suffix: str) -> str:
    matches = [
        document
        for document in documents
        if re.search(rf"^kind:\s*{re.escape(kind)}\s*$", document, flags=re.MULTILINE)
        and re.search(
            rf"^\s*name:\s*[\"']?[^\"'\s]*{re.escape(name_suffix)}[\"']?\s*$",
            document,
            flags=re.MULTILINE,
        )
    ]
    if len(matches) != 1:
        raise ValueError(
            f"expected one {kind} ending in {name_suffix}; found {len(matches)}"
        )
    return matches[0]


def require(document: str, pattern: str, description: str) -> None:
    if not re.search(pattern, document, flags=re.MULTILINE):
        raise ValueError(f"missing {description}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()

    documents = parse_documents(args.manifest)
    test_pod = one_document(documents, "Pod", "-test-connection")
    test_policy = one_document(documents, "NetworkPolicy", "-helm-test")

    require(
        test_pod,
        r"^\s+app\.kubernetes\.io/component:\s*helm-test\s*$",
        "helm-test component label on the Helm test pod",
    )
    require(
        test_policy,
        r"^\s+app\.kubernetes\.io/component:\s*helm-test\s*$",
        "helm-test pod selector",
    )
    require(
        test_policy,
        r"^\s+kubernetes\.io/metadata\.name:\s*kube-system\s*$",
        "kube-system DNS namespace selector",
    )
    require(test_policy, r"(?s)protocol:\s*UDP\s+port:\s*53", "UDP DNS egress")
    require(test_policy, r"(?s)protocol:\s*TCP\s+port:\s*53", "TCP DNS egress")
    require(
        test_policy,
        r"^\s+app\.kubernetes\.io/component:\s*frontend\s*$",
        "frontend egress selector",
    )
    require(test_policy, r"(?s)protocol:\s*TCP\s+port:\s*8080", "frontend egress")

    print("NetworkPolicy manifest contract validated")


if __name__ == "__main__":
    main()
