import assert from "node:assert/strict";
import test from "node:test";

import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { IncidentDetailAccessLayout } from "./access.js";


test("incident detail keeps timeline visible and gates only mutation controls", () => {
  const timeline = React.createElement("section", null, "Incident timeline");
  const mutation = React.createElement("section", null, "Add update Resolve");
  const readOnlyNotice = React.createElement("p", null, "Read-only environment");

  const readOnlyMarkup = renderToStaticMarkup(
    React.createElement(IncidentDetailAccessLayout, {
      mutation,
      readOnlyNotice,
      timeline,
      writesEnabled: false,
    }),
  );

  assert.match(readOnlyMarkup, /Incident timeline/);
  assert.match(readOnlyMarkup, /Read-only environment/);
  assert.doesNotMatch(readOnlyMarkup, /Add update Resolve/);
});
