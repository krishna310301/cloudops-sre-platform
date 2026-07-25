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
const runId = __ENV.EVIDENCE_RUN_ID || "";

if (
  !smokeTest &&
  (!summaryPath || !runId || k6Version === "unknown")
) {
  throw new Error(
    "full HPA evidence runs require EVIDENCE_SUMMARY_PATH, EVIDENCE_RUN_ID, and K6_VERSION",
  );
}

http.setResponseCallback(http.expectedStatuses(200));

const status200 = new Counter("cloudops_status_200");
const unexpectedHttpStatuses = new Counter("cloudops_unexpected_http_statuses");
const transportErrors = new Counter("cloudops_transport_errors");
const invalidHpaResponses = new Counter("cloudops_invalid_hpa_responses");
const status2xx = new Counter("cloudops_status_2xx");
const status3xx = new Counter("cloudops_status_3xx");
const status4xx = new Counter("cloudops_status_4xx");
const status5xx = new Counter("cloudops_status_5xx");

export const options = {
  summaryTrendStats: ["avg", "min", "med", "max", "p(50)", "p(90)", "p(95)", "p(99)"],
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

  const validHpaResponse = (() => {
    try {
      return response.json("purpose") === "hpa-demo";
    } catch {
      return false;
    }
  })();

  if (response.status === 0) {
    transportErrors.add(1);
  } else if (response.status >= 200 && response.status < 300) {
    status2xx.add(1);
  } else if (response.status >= 300 && response.status < 400) {
    status3xx.add(1);
  } else if (response.status >= 400 && response.status < 500) {
    status4xx.add(1);
  } else if (response.status >= 500 && response.status < 600) {
    status5xx.add(1);
  }

  if (response.status === 200) {
    status200.add(1);
    if (!validHpaResponse) {
      invalidHpaResponses.add(1);
    }
  } else if (response.status === 0) {
    // Already counted in the exclusive transport/status-class partition.
  } else {
    unexpectedHttpStatuses.add(1, { status: String(response.status) });
  }

  check(response, {
    "status is 200": (res) => res.status === 200,
    "hpa demo response": () => validHpaResponse,
  });

  if (response.status !== 200 || !validHpaResponse) {
    const reason =
      response.status === 0
        ? "transport_error"
        : response.status !== 200
          ? "unexpected_http_status"
          : "invalid_hpa_response";
    console.error(
      JSON.stringify({
        event: "hpa_request_failed",
        error_code: response.error_code || 0,
        iteration: exec.scenario.iterationInTest,
        reason,
        request_id:
          response.headers["X-Request-Id"] ||
          response.headers["X-Request-ID"] ||
          "",
        run_id: runId,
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
      run_id: runId,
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
        invalid_hpa_responses: metricCount(
          "cloudops_invalid_hpa_responses",
        ),
        status_classes: {
          transport: metricCount("cloudops_transport_errors"),
          "2xx": metricCount("cloudops_status_2xx"),
          "3xx": metricCount("cloudops_status_3xx"),
          "4xx": metricCount("cloudops_status_4xx"),
          "5xx": metricCount("cloudops_status_5xx"),
        },
        http_req_failed_rate:
          data.metrics.http_req_failed?.values?.rate || 0,
        latency_ms: {
          p50: data.metrics.http_req_duration?.values?.["p(50)"] || 0,
          p90: data.metrics.http_req_duration?.values?.["p(90)"] || 0,
          p95: data.metrics.http_req_duration?.values?.["p(95)"] || 0,
          p99: data.metrics.http_req_duration?.values?.["p(99)"] || 0,
        },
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
