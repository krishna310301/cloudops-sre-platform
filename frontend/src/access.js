import React from "react";


export function IncidentDetailAccessLayout({
  mutation,
  readOnlyNotice,
  timeline,
  writesEnabled,
}) {
  return React.createElement(
    React.Fragment,
    null,
    timeline,
    writesEnabled ? mutation : readOnlyNotice,
  );
}
