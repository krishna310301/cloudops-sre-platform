import assert from "node:assert/strict";
import test from "node:test";

import {
  formatRequestRate,
  formatSliPercent,
  sliSourceMessage,
} from "./reliability.js";


test("formats Prometheus ratios and request rates without inventing data", () => {
  assert.equal(formatSliPercent(0.9995), "99.950%");
  assert.equal(formatSliPercent(null), "No data");
  assert.equal(formatRequestRate(2.456), "2.46 req/s");
  assert.equal(formatRequestRate(undefined), "No data");
});


test("explains each SLI source state explicitly", () => {
  assert.equal(sliSourceMessage("available"), "Prometheus recording rules · 5m window");
  assert.equal(sliSourceMessage("unconfigured"), "Prometheus is not configured");
  assert.equal(sliSourceMessage("unavailable"), "Prometheus is unavailable");
  assert.equal(sliSourceMessage("no_data"), "No eligible request samples in the 5m window");
});
