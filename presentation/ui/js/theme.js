/* Light or dark: the system's choice until the reader picks one, remembered in this browser. */

import { byId } from "./dom.js";

const KEY = "legal-review-agent:theme";

function current() {
  return document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
}

function show() {
  const next = current() === "dark" ? "light" : "dark";
  byId("theme").textContent = next === "dark" ? "☾" : "☀";
  byId("theme").setAttribute("aria-label", `Switch to the ${next} theme`);
  byId("theme").title = `Switch to the ${next} theme`;
}

export function initTheme() {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
  } catch {
    // storage can be blocked; the system's choice still works
  }

  show();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", show);
  byId("theme").addEventListener("click", () => {
    const next = current() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // not remembered, which is all that is lost
    }
    show();
  });
}
