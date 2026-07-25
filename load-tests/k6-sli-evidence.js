import http from "k6/http";
import { check } from "k6";
import exec from "k6/execution";

const baseUrl = (__ENV.BASE_URL || "http://localhost:8080").replace(/\/$/, "");
const duration = __ENV.EVIDENCE_DURATION || "7m";
const requestRate = Number.parseInt(__ENV.REQUEST_RATE || "5", 10);
const summaryPath = __ENV.EVIDENCE_SUMMARY_PATH;
const k6Version = __ENV.K6_VERSION || "unknown";

const routes = [
  ...Array(8).fill("/api/summary"),
  ...Array(6).fill("/api/services"),
  ...Array(3).fill("/api/incidents"),
  ...Array(3).fill("/api/deployments"),
];

export const options = {
  scenarios: {
    sli_evidence: {
      executor: "constant-arrival-rate",
      rate: requestRate,
      timeUnit: "1s",
      duration,
      preAllocatedVUs: 10,
      maxVUs: 50,
    },
  },
  thresholds: {
    dropped_iterations: ["count==0"],
  },
};

export default function () {
  const route = routes[exec.scenario.iterationInTest % routes.length];
  const response = http.get(`${baseUrl}${route}`, {
    tags: { evidence_route: route },
  });

  check(response, {
    "read-only API response is 200": (result) => result.status === 200,
  });
}

export function handleSummary(data) {
  const completedAt = new Date().toISOString();
  const summary = {
    schema_version: 1,
    profile_id: "cloudops-read-only-sli-v1",
    completed_at: completedAt,
    k6_version: k6Version,
    configured: {
      duration,
      request_rate_per_second: requestRate,
      route_weights: {
        "/api/summary": 8,
        "/api/services": 6,
        "/api/incidents": 3,
        "/api/deployments": 3,
      },
    },
    observed: {
      test_run_duration_ms: data.state.testRunDurationMs,
      http_requests: data.metrics.http_reqs.values.count,
      checks_passed: data.metrics.checks.values.passes,
      checks_failed: data.metrics.checks.values.fails,
      dropped_iterations: data.metrics.dropped_iterations.values.count,
    },
  };
  const renderedSummary = `${JSON.stringify(summary, null, 2)}\n`;
  const outputs = { stdout: renderedSummary };
  if (summaryPath) {
    outputs[summaryPath] = renderedSummary;
  }
  return outputs;
}
