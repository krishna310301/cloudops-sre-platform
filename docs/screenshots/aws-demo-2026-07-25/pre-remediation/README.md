# Pre-Remediation Run

The repository retains this first pass as decision evidence. The operator
rejected it as the accepted validation result.

The read-only workload completed 2,101 requests with 2,101 passed checks, zero
failed checks, and zero dropped iterations. Prometheus measured `1.0000`
availability and `1.0000` of eligible requests at or below 500 ms.

The run was rejected because ECR scanning found:

| Image | Critical | High | Medium | Low |
|---|---:|---:|---:|---:|
| Backend | 4 | 8 | 4 | 1 |
| Frontend | 4 | 30 | 35 | 7 |

These scan counts are operator-recorded; this directory does not retain the raw
ECR command output.

The findings were traced to the runtime base packages. The project refreshed
and digest-pinned the Python Alpine and stable Nginx bases, rebuilt and tested
both images, and required ECR rescans before rollout. The operator recorded zero
findings in both replacement scans, after which the final workload was rerun.

Keeping this pass makes the engineering decision auditable: good reliability
numbers did not override a failed security gate.
