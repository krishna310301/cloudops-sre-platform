import http from "k6/http";
import { check, sleep } from "k6";
import exec from "k6/execution";
import { Counter } from "k6/metrics";

const baseUrl = __ENV.BASE_URL || "http://localhost:8080";
const targetPath = __ENV.TARGET_PATH || "/api/demo/cpu";
const durationMs = __ENV.CPU_DURATION_MS || "350";
const smokeTest = String(__ENV.SMOKE_TEST || "false").toLowerCase() === "true";
const summaryPath = __ENV.EVIDENCE_SUMMARY_PATH;
const k6Version = __ENV.K6_VERSION || "unknown";

const status200 = new Counter("cloudops_status_200");
const unexpectedHttpStatuses = new Counter("cloudops_unexpected_http_statuses");
const transportErrors = new Counter("cloudops_transport_errors");

export const options = {
  scenarios: smokeTest
    ? {
        smoke: {
          executor: "shared-iterations",
          vus: 1,
          iterations: 1,
          maxDuration: "30s",
        },
      }
    : {
        hpa_scale_out: {
          executor: "ramping-vus",
          stages: [
            { duration: "1m", target: 20 },
            { duration: "4m", target: 60 },
            { duration: "2m", target: 60 },
            { duration: "2m", target: 0 },
          ],
          gracefulRampDown: "20s",
        },
      },
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<2500"],
  },
};

export default function () {
  const response = http.get(`${baseUrl}${targetPath}?duration_ms=${durationMs}`, {
    tags: {
      endpoint: "hpa-cpu-demo",
    },
  });

  if (response.status === 200) {
    status200.add(1);
  } else if (response.status === 0) {
    transportErrors.add(1);
  } else {
    unexpectedHttpStatuses.add(1, { status: String(response.status) });
  }

  check(response, {
    "status is 200": (res) => res.status === 200,
    "hpa demo response": (res) => {
      try {
        return res.json("purpose") === "hpa-demo";
      } catch {
        return false;
      }
    },
  });

  if (response.status !== 200) {
    console.error(
      JSON.stringify({
        event: "hpa_request_failed",
        error: response.error || "",
        error_code: response.error_code || 0,
        iteration: exec.scenario.iterationInTest,
        request_id:
          response.headers["X-Request-Id"] ||
          response.headers["X-Request-ID"] ||
          "",
        status: response.status,
        vu: exec.vu.idInTest,
      }),
    );
  }

  sleep(0.2);
}

export function handleSummary(data) {
  const metricCount = (name) => data.metrics[name]?.values?.count || 0;
  const renderedSummary = `${JSON.stringify(
    {
      schema_version: 1,
      profile_id: "cloudops-hpa-v2",
      completed_at: new Date().toISOString(),
      k6_version: k6Version,
      configured: {
        target_path: targetPath,
        cpu_duration_ms: Number.parseInt(durationMs, 10),
        smoke_test: smokeTest,
        stages: smokeTest
          ? []
          : [
              { duration: "1m", target: 20 },
              { duration: "4m", target: 60 },
              { duration: "2m", target: 60 },
              { duration: "2m", target: 0 },
            ],
      },
      observed: {
        test_run_duration_ms: data.state.testRunDurationMs,
        http_requests: metricCount("http_reqs"),
        checks_passed: data.metrics.checks?.values?.passes || 0,
        checks_failed: data.metrics.checks?.values?.fails || 0,
        dropped_iterations: metricCount("dropped_iterations"),
        status_200: metricCount("cloudops_status_200"),
        unexpected_http_statuses: metricCount(
          "cloudops_unexpected_http_statuses",
        ),
        transport_errors: metricCount("cloudops_transport_errors"),
        http_req_failed_rate:
          data.metrics.http_req_failed?.values?.rate || 0,
        http_req_duration_p95_ms:
          data.metrics.http_req_duration?.values?.["p(95)"] || 0,
      },
    },
    null,
    2,
  )}\n`;
  const outputs = { stdout: renderedSummary };
  if (summaryPath) {
    outputs[summaryPath] = renderedSummary;
  }
  return outputs;
}
