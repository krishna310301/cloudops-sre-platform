import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from capture_hpa_timeline import snapshot_from_payloads  # noqa: E402


class HpaTimelineTest(unittest.TestCase):
    def test_normalizes_public_kubernetes_resources_into_one_sample(self):
        hpa = {
            "spec": {
                "metrics": [
                    {
                        "resource": {
                            "target": {
                                "type": "Utilization",
                                "averageUtilization": 60,
                            }
                        }
                    }
                ]
            },
            "status": {
                "currentReplicas": 6,
                "desiredReplicas": 6,
                "currentMetrics": [
                    {
                        "resource": {
                            "current": {"averageUtilization": 444}
                        }
                    }
                ],
            },
        }
        deployment = {
            "spec": {"replicas": 6},
            "status": {"readyReplicas": 6, "availableReplicas": 6},
        }
        pods = {
            "items": [
                {
                    "status": {
                        "containerStatuses": [
                            {"ready": True, "restartCount": 0}
                        ]
                    }
                }
                for _ in range(6)
            ]
        }

        sample = snapshot_from_payloads(
            hpa=hpa,
            deployment=deployment,
            pods=pods,
            captured_at="2026-07-25T22:04:00+00:00",
        )

        self.assertEqual(sample["hpa"]["current_replicas"], 6)
        self.assertEqual(sample["hpa"]["desired_replicas"], 6)
        self.assertEqual(sample["hpa"]["current_cpu_percent"], 444)
        self.assertEqual(sample["hpa"]["target_cpu_percent"], 60)
        self.assertEqual(sample["deployment"]["ready_replicas"], 6)
        self.assertEqual(sample["pods"], {"total": 6, "ready": 6, "restarts": 0})


if __name__ == "__main__":
    unittest.main()
