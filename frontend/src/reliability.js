export function formatSliPercent(value) {
  return Number.isFinite(value) ? `${(value * 100).toFixed(3)}%` : "No data";
}

export function formatRequestRate(value) {
  return Number.isFinite(value) ? `${value.toFixed(2)} req/s` : "No data";
}

export function sliSourceMessage(state) {
  return {
    available: "Prometheus recording rules · 5m window",
    unconfigured: "Prometheus is not configured",
    unavailable: "Prometheus is unavailable",
    no_data: "No eligible request samples in the 5m window",
  }[state] || "SLI source state is unknown";
}
