#!/usr/bin/env python3
"""Validate the rendered workload security-context contract."""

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
        if re.search(rf"^kind:\s*{re.escape(kind)}\s*$", document, re.MULTILINE)
        and re.search(
            rf"^\s*name:\s*[\"']?[^\"'\s]*{re.escape(name_suffix)}[\"']?\s*$",
            document,
            re.MULTILINE,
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


def validate_workload(
    document: str,
    *,
    label: str,
    run_as_user: int,
    require_fs_group: bool = True,
) -> None:
    require(document, r"^\s+runAsNonRoot:\s+true\s*$", f"{label} runAsNonRoot")
    require(
        document,
        rf"^\s+runAsUser:\s+{run_as_user}\s*$",
        f"{label} numeric runAsUser",
    )
    require(
        document,
        rf"^\s+runAsGroup:\s+{run_as_user}\s*$",
        f"{label} numeric runAsGroup",
    )
    if require_fs_group:
        require(
            document,
            rf"^\s+fsGroup:\s+{run_as_user}\s*$",
            f"{label} numeric fsGroup",
        )
    require(
        document,
        r"^\s+type:\s+RuntimeDefault\s*$",
        f"{label} RuntimeDefault seccomp",
    )
    require(
        document,
        r"^\s+allowPrivilegeEscalation:\s+false\s*$",
        f"{label} privilege-escalation block",
    )
    require(
        document,
        r"^\s+readOnlyRootFilesystem:\s+true\s*$",
        f"{label} read-only root filesystem",
    )
    require(document, r"^\s+-\s+ALL\s*$", f"{label} dropped Linux capabilities")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()

    documents = parse_documents(args.manifest)
    workloads = [
        ("Deployment", "-backend", "backend Deployment", 1000, True),
        ("Job", "-backend-migrate", "backend migration Job", 1000, True),
        ("Deployment", "-frontend", "frontend Deployment", 101, True),
        ("Pod", "-test-connection", "Helm test Pod", 65534, False),
    ]
    for kind, suffix, label, run_as_user, require_fs_group in workloads:
        validate_workload(
            one_document(documents, kind, suffix),
            label=label,
            run_as_user=run_as_user,
            require_fs_group=require_fs_group,
        )

    print("Runtime security manifest contract validated")


if __name__ == "__main__":
    main()
