from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from validate_runtime_security_manifests import validate_workload  # noqa: E402


VALID_WORKLOAD = """
spec:
  securityContext:
    fsGroup: 1000
    runAsGroup: 1000
    runAsNonRoot: true
    runAsUser: 1000
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: backend
      securityContext:
        allowPrivilegeEscalation: false
        capabilities:
          drop:
            - ALL
        readOnlyRootFilesystem: true
"""


def test_accepts_complete_numeric_restricted_context() -> None:
    validate_workload(
        VALID_WORKLOAD,
        label="backend Deployment",
        run_as_user=1000,
    )


def test_rejects_named_image_user_without_numeric_runtime_identity() -> None:
    invalid_workload = VALID_WORKLOAD.replace("    runAsUser: 1000\n", "")

    with pytest.raises(ValueError, match="numeric runAsUser"):
        validate_workload(
            invalid_workload,
            label="backend Deployment",
            run_as_user=1000,
        )
