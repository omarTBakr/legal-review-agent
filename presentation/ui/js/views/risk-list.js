/*
 * A list of risks, by topic when it is long.
 *
 * A review of a long contract finds seventy risks. Showing only the serious
 * ones hid most of what was found, so a long list is a set of headings with
 * counts instead: everything is accounted for on the first screen, and nothing
 * needs scrolling past.
 */

import { el } from "../dom.js";
import { plural } from "../format.js";
import { SEVERITIES, severityRank } from "../labels.js";
import { countBySeverity, severityBar } from "./severity.js";

// up to this many, a list is short enough to read whole
const SHORT_LIST = 10;
const OTHER = "Other terms";

/** [name, risks] pairs: the group with the most critical risks first, then high, and so on. */
export function byGroup(risks) {
  const groups = new Map();
  for (const risk of risks) {
    const name = risk.group || OTHER;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(risk);
  }

  const counted = [...groups].map(([name, members]) => ({ name, members, counts: countBySeverity(members) }));
  counted.sort((a, b) => {
    for (const band of SEVERITIES) {
      const gap = (b.counts[band] || 0) - (a.counts[band] || 0);
      if (gap) return gap;
    }
    return a.name.localeCompare(b.name);
  });

  return counted.map(({ name, members }) => [name, members]);
}

function groupCounts(risks) {
  const counts = countBySeverity(risks);

  return SEVERITIES.filter((band) => counts[band]).map((band) =>
    el("span", { class: `severity severity-${band}` }, `${counts[band]} ${band}`),
  );
}

function groupSection([name, risks], row, open) {
  const section = el(
    "details",
    { class: "risk-group" },
    el(
      "summary",
      {},
      el("span", { class: "risk-group-name" }, name),
      el("span", { class: "risk-group-counts" }, groupCounts(risks)),
    ),
    el("ol", { class: "risks" }, risks.map(row)),
  );
  section.open = open;

  return section;
}

/** The risks as rows, or under closed headings when there are many, so all of them fit on one screen. */
export function riskGroups(risks, row, openAll = false) {
  const sorted = [...risks].sort((a, b) => severityRank(a.severity) - severityRank(b.severity));
  if (sorted.length <= SHORT_LIST) return el("ol", { class: "risks" }, sorted.map(row));

  return el(
    "div",
    { class: "risk-groups" },
    byGroup(sorted).map((group) => groupSection(group, row, openAll)),
  );
}

/** One document's risks: the severity bar, a chip per severity that filters the list, and the list. */
export function riskList(risks, row) {
  const counts = countBySeverity(risks);
  const shown = SEVERITIES.filter((band) => counts[band]);
  const status = el("span", { class: "visually-hidden", role: "status" });
  const holder = el("div", {});
  const grouped = risks.length > SHORT_LIST;
  let only = "";
  let open = false;

  const chips = shown.map((band) =>
    el(
      "button",
      {
        type: "button",
        class: `severity severity-${band} severity-chip`,
        onclick: () => {
          only = only === band ? "" : band;
          update();
        },
      },
      `${counts[band]} ${band}`,
    ),
  );

  const toggle = el("button", {
    type: "button",
    class: "link-button risk-groups-toggle",
    onclick: () => {
      open = !open;
      update();
    },
  });

  function update() {
    const visible = only ? risks.filter((risk) => risk.severity === only) : risks;
    holder.replaceChildren(riskGroups(visible, row, open || Boolean(only)));
    chips.forEach((chip, index) => chip.setAttribute("aria-pressed", String(shown[index] === only)));
    toggle.hidden = !grouped || Boolean(only);
    toggle.textContent = open ? "Close all topics" : "Open all topics";
    status.textContent = only ? `Showing ${plural(counts[only], `${only} risk`, `${only} risks`)}` : "Showing all risks";
  }

  update();

  return el(
    "div",
    {},
    el(
      "div",
      { class: "severity-overview" },
      severityBar(counts),
      shown.length > 1 || grouped
        ? el("div", { class: "severity-chips", role: "group", "aria-label": "Show one severity" }, chips, toggle, status)
        : null,
    ),
    holder,
  );
}
