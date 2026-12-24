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

const SERIOUS = ["critical", "high"];
// up to this many, a list is short enough to read whole
const SHORT_LIST = 10;

/** How many lesser risks to fold away: none when the list is short, or when nothing in it is serious. */
export function foldedCount(counts) {
  const of = (bands) => bands.reduce((sum, band) => sum + (counts[band] || 0), 0);
  const total = of(SEVERITIES);
  const serious = of(SERIOUS);

  return total > SHORT_LIST && serious ? total - serious : 0;
}

/**
 * The bar, a chip per severity that hides the others in `list`, and, on a long
 * list, a button that brings back the medium and low risks folded away at first.
 *
 * Each row in the list carries its severity in `data-severity`. A document
 * whose risks are all of one kind has nothing to filter and gets the bar alone.
 */
export function severityFilter(risks, list) {
  const counts = countBySeverity(risks);
  const shown = SEVERITIES.filter((band) => counts[band]);
  const status = el("span", { class: "visually-hidden", role: "status" });
  const lesser = foldedCount(counts);
  let only = "";
  let folded = lesser > 0;

  const hidden = (band) => (only ? band !== only : folded && !SERIOUS.includes(band));

  const chips = shown.map((band) =>
    el(
      "button",
      {
        type: "button",
        class: `severity severity-${band} severity-chip`,
        "aria-pressed": "false",
        onclick: () => {
          only = only === band ? "" : band;
          update();
        },
      },
      `${counts[band]} ${band}`,
    ),
  );

  const more = lesser
    ? el("button", {
        type: "button",
        class: "link-button severity-more",
        onclick: () => {
          folded = !folded;
          update();
        },
      })
    : null;

  function update() {
    for (const row of list.children) row.hidden = hidden(row.dataset.severity);
    chips.forEach((chip, index) => chip.setAttribute("aria-pressed", String(shown[index] === only)));
    if (more) {
      more.hidden = Boolean(only);
      more.setAttribute("aria-expanded", String(!folded));
      more.textContent = folded ? `Show ${lesser} medium and low` : "Show only critical and high";
    }
    if (only) status.textContent = `Showing ${plural(counts[only], `${only} risk`, `${only} risks`)}`;
    else status.textContent = folded ? "Showing critical and high risks" : "Showing all risks";
  }

  update();

  return el(
    "div",
    { class: "severity-overview" },
    severityBar(counts),
    shown.length > 1
      ? el("div", { class: "severity-chips", role: "group", "aria-label": "Show one severity" }, chips, more, status)
      : null,
  );
}
