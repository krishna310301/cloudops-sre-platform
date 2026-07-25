import json
import sys
from io import StringIO
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import prometheus as prometheus_module  # noqa: E402
from app.prometheus import PrometheusClient, PrometheusError  # noqa: E402


def test_query_scalar_rejects_non_finite_values(monkeypatch):
    payload = {
        "status": "success",
        "data": {
            "result": [
                {
                    "metric": {"namespace": "cloudops", "service": "backend"},
                    "value": [1785000000, "NaN"],
                }
            ]
        },
    }
    monkeypatch.setattr(
        prometheus_module,
        "urlopen",
        lambda *_args, **_kwargs: StringIO(json.dumps(payload)),
    )

    client = PrometheusClient("http://prometheus:9090", timeout_seconds=1)

    with pytest.raises(PrometheusError, match="non-finite"):
        client.query_scalar(
            "cloudops:sli_availability:ratio_rate5m",
            "cloudops",
            "backend",
        )
