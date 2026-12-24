/*
 * How serious a set of risks is, at a glance: one bar split by severity.
 *
 * The numbers are always written beside the colours, so the bar is never the
 * only place the information is.
 */

import { el } from "../dom.js";
import { SEVERITIES } from "../labels.js";

export function countBySeverity(risks) {
  const counts = {};
  for (const risk of risks) counts[risk.severity] = (counts[risk.severity] || 0) + 1;

  return counts;
}

export function severityBar(counts) {
  const shown = SEVERITIES.filter((band) => counts[band]);
  if (!shown.length) return null;

  return el(
    "div",
    { class: "severity-bar", "aria-hidden": "true" },
    shown.map((band) => el("span", { class: `band band-${band}`, style: `flex-grow: ${counts[band]}` })),
  );
}
