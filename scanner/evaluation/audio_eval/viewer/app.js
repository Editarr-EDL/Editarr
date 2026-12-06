// Loads summary.json, wires the tabs, and re-renders views when thresholds change.

import { renderEvents } from "./events-view.js";
import { renderFilms } from "./films-view.js";
import { renderFlags } from "./flags-view.js";
import { renderModels } from "./models-view.js";
import { setThresholdMode, state } from "./state.js";

const views = { models: renderModels, events: renderEvents, films: renderFilms, flags: renderFlags };

function activeTab() {
  const tab = (location.hash || "#models").slice(1).split("?")[0];
  return views[tab] ? tab : "models";
}

export function render() {
  const tab = activeTab();
  for (const name of Object.keys(views)) {
    const section = document.getElementById(`view-${name}`);
    section.hidden = name !== tab;
    document.querySelector(`[data-tab="${name}"]`).classList.toggle("active", name === tab);
  }
  views[tab](document.getElementById(`view-${tab}`), render);
}

async function load() {
  try {
    const response = await fetch("summary.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`summary.json: HTTP ${response.status}`);
    state.summary = await response.json();
  } catch (error) {
    const message = document.getElementById("load-error");
    message.hidden = false;
    message.textContent = `Could not load summary.json (${error.message}). Run ` +
      "`editarr-evaluate-audio summarize`, then `serve`.";
    return;
  }
  setThresholdMode("default");
  const scope = document.getElementById("scope");
  scope.addEventListener("change", () => {
    state.scope = scope.value;
    setThresholdMode(state.thresholdMode === "best" ? "best" : "default");
    render();
  });
  const { summary } = state;
  const events = summary.films.reduce((sum, film) => sum + film.events.length, 0);
  document.getElementById("subtitle").textContent =
    `${summary.models.length} models · ${summary.films.length} films · ${events} tagged moments ` +
    `(${summary.tags.join(", ")}) · match window: tag ± ${summary.tolerance_s}s on a ` +
    `${summary.grid_s}s grid · generated ${new Date(summary.generated_at).toLocaleString()}`;
  window.addEventListener("hashchange", render);
  render();
}

load();
