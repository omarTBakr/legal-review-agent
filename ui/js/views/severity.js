/*
 * How serious a set of risks is, at a glance: one bar split by severity.
 *
 * The numbers are always written beside the colours, so the bar is never the
 * only place the information is.
 */

import { el } from "../dom.js";
import { plural } from "../format.js";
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

/**
 * The bar, and a chip per severity that hides the others in `list`.
 *
 * Each row in the list carries its severity in `data-severity`. A document
 * whose risks are all of one kind has nothing to filter and gets the bar alone.
 */
export function severityFilter(risks, list) {
  const counts = countBySeverity(risks);
  const shown = SEVERITIES.filter((band) => counts[band]);
  const status = el("span", { class: "visually-hidden", role: "status" });
  let only = "";

  const chips = shown.map((band) =>
    el(
      "button",
      {
        type: "button",
        class: `severity severity-${band} severity-chip`,
        "aria-pressed": "false",
        onclick: () => {
          only = only === band ? "" : band;
          for (const row of list.children) row.hidden = Boolean(only) && row.dataset.severity !== only;
          chips.forEach((chip, index) => chip.setAttribute("aria-pressed", String(shown[index] === only)));
          status.textContent = only ? `Showing ${plural(counts[only], `${only} risk`, `${only} risks`)}` : "Showing all risks";
        },
      },
      `${counts[band]} ${band}`,
    ),
  );

  return el(
    "div",
    { class: "severity-overview" },
    severityBar(counts),
    shown.length > 1 ? el("div", { class: "severity-chips", role: "group", "aria-label": "Show one severity" }, chips, status) : null,
  );
}
