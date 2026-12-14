// Every tagged moment with each model's outcome; a row expands to the transcript, the
// audio, and each model's evidence.

import {
  el, filmsInScope, formatTime, models, num, outcome, previewSrc, state, tagLabel,
} from "./state.js";

const filters = { film: "all", tag: "all", status: "all", model: "", text: "" };
const expanded = new Set();
const SYMBOL = { caught: "✓", other: "≈", missed: "✗", none: "·" };

let focusEvent = null;

/**
 * Whether one event's model outcomes pass the "Show" filter.
 *
 * `states` holds every model's outcome and `chosen` the chosen model's (if any). `none`
 * means not scored (outside the model's films or minutes) and never counts as missed.
 */
export function statusMatches(status, states, chosen) {
  const outcomes = states.filter((value) => value !== "none");
  const caught = outcomes.filter((value) => value === "caught").length;
  if (status === "missed-all") return caught === 0;
  if (status === "caught-all") return caught === outcomes.length;
  if (status === "split") return caught > 0 && caught < outcomes.length;
  if (status === "model-missed" && chosen) return chosen !== "caught" && chosen !== "none";
  if (status === "model-caught" && chosen) return chosen === "caught";
  return true;
}

function rows() {
  const list = [];
  for (const film of filmsInScope()) {
    if (filters.film !== "all" && film.imdb_id !== filters.film) continue;
    for (const event of film.events) list.push({ film, event });
  }
  const chosenModel = models().find((candidate) => candidate.id === filters.model);
  return list.filter(({ event }) => {
    if (filters.tag !== "all" && event.tag !== filters.tag) return false;
    const states = models().map((model) => outcome(model, event.models[model.id]).state);
    const chosen = chosenModel && outcome(chosenModel, event.models[chosenModel.id]).state;
    if (!statusMatches(filters.status, states, chosen)) return false;
    if (filters.text) {
      const text = event.transcript.map((line) => line.text).join(" ").toLowerCase();
      if (!text.includes(filters.text.toLowerCase())) return false;
    }
    return true;
  });
}

function select(label, key, options, render) {
  return el("label", {}, `${label} `, el("select", {
    onchange: (event) => { filters[key] = event.target.value; render(); },
  }, options.map(([value, text]) => el("option", { value, selected: filters[key] === value }, text))));
}

function controls(render) {
  const films = [["all", "All films"],
    ...filmsInScope().map((film) => [film.imdb_id, `${film.title} (${film.events.length})`])];
  const tags = [["all", "All tags"], ...state.summary.tags.map((tag) => [tag, tagLabel(tag)])];
  const statuses = [["all", "All moments"], ["missed-all", "Missed by every model"],
    ["caught-all", "Caught by every model"], ["split", "Models disagree"],
    ["model-missed", "Missed by the chosen model"], ["model-caught", "Caught by the chosen model"]];
  const modelOptions = [["", "(choose model)"], ...models().map((model) => [model.id, model.id])];
  return el("div", { class: "controls" },
    select("Film", "film", films, render), select("Tag", "tag", tags, render),
    select("Show", "status", statuses, render), select("Model", "model", modelOptions, render),
    el("label", {}, "Transcript contains ", el("input", {
      type: "search", value: filters.text,
      onchange: (event) => { filters.text = event.target.value; render(); },
    })));
}

function excerpt(event) {
  const [start, end] = event.window;
  return event.transcript
    .filter((line) => line.start <= end && line.end >= start)
    .map((line) => line.text).join(" ");
}

function cell(model, event) {
  const result = outcome(model, event.models[model.id]);
  const row = result.row;
  const score = row && row.score !== null && model.kind === "scores" ? num(row.score, 2) : "";
  const evidence = row?.evidence ? `${formatTime(row.evidence.start)} “${row.evidence.text}”` : "";
  const title = result.state === "other"
    ? `Flagged under another category: ${row.other}` : evidence || "No flag in window";
  return el("td", { class: `outcome ${result.state}`, title },
    SYMBOL[result.state], score ? el("small", {}, ` ${score}`) : null);
}

function detail(film, event, span) {
  const [start, end] = event.window;
  const audio = film.preview
    ? el("audio", { controls: true, preload: "none", src: previewSrc(film, start - 2) })
    : el("p", { class: "muted" }, "No audio preview (transcribed with --no-preview).");
  const lines = el("ol", { class: "transcript" }, event.transcript.map((line) => el("li", {
    class: line.start <= end && line.end >= start ? "in-window" : null,
  }, el("span", { class: "time" }, formatTime(line.start)), " ", line.text)));
  const evidence = el("ul", { class: "evidence" }, models().map((model) => {
    const result = outcome(model, event.models[model.id]);
    const row = result.row;
    return el("li", { class: result.state },
      el("strong", {}, `${SYMBOL[result.state]} ${model.id}`),
      row?.score !== null && row?.score !== undefined && model.kind === "scores"
        ? ` score ${num(row.score, 3)}` : "",
      row?.evidence ? ` — ${formatTime(row.evidence.start)} “${row.evidence.text}”` : "",
      row?.evidence?.label ? ` [${row.evidence.label}]` : "",
      result.state === "other" ? ` (flagged as ${row.other})` : "");
  }));
  return el("tr", { class: "detail" }, el("td", { colspan: span },
    el("div", { class: "detail-grid" },
      el("div", {}, el("h4", {}, `Transcript (match window ${formatTime(start)}–${formatTime(end)})`),
        audio, lines),
      el("div", {}, el("h4", {}, "Model evidence"), evidence))));
}

export function renderEvents(section, render) {
  const list = rows();
  const columnsBefore = filters.film === "all" ? 6 : 5;
  const head = el("tr", {},
    el("th", {}, el("span", { class: "visually-hidden" }, "Details")),
    filters.film === "all" ? el("th", {}, "Film") : null,
    el("th", {}, "Time"), el("th", {}, "Tag"), el("th", {}, "Transcript in window"),
    el("th", { title: "Models that caught it" }, "Caught by"),
    models().map((model) => el("th", { class: "model-col", title: model.display_name }, model.id)));
  const body = [];
  let focus = null;
  for (const { film, event } of list) {
    const caught = models().filter((model) => outcome(model, event.models[model.id]).state === "caught");
    const scored = models().filter((model) => event.models[model.id]);
    const open = expanded.has(event.id);
    const toggle = () => { open ? expanded.delete(event.id) : expanded.add(event.id); render(); };
    const button = el("button", {
      type: "button", class: "expand", "aria-expanded": String(open),
      "aria-label": `${open ? "Hide" : "Show"} details: ${tagLabel(event.tag)} at ` +
        `${formatTime(event.start)}${filters.film === "all" ? ` in ${film.title}` : ""}`,
      onclick: (click) => { click.stopPropagation(); focusEvent = event.id; toggle(); },
    }, open ? "▾" : "▸");
    if (focusEvent === event.id) focus = button;
    body.push(el("tr", { class: `event ${open ? "open" : ""}`, onclick: toggle },
    el("td", {}, button),
    filters.film === "all" ? el("td", { class: "film" }, film.title) : null,
    el("td", { class: "time" }, `${formatTime(event.start)}–${formatTime(event.end)}`),
    el("td", {}, el("span", { class: `tag ${event.tag}` }, tagLabel(event.tag))),
    el("td", { class: "excerpt" }, el("div", { class: "clamp", title: excerpt(event) },
      excerpt(event) || el("span", { class: "muted" }, "(no speech transcribed)"))),
    el("td", { class: "num", title: "Caught / models that scored this moment" },
      `${caught.length}/${scored.length}`),
    models().map((model) => cell(model, event))));
    if (open) body.push(detail(film, event, columnsBefore + models().length));
  }
  section.replaceChildren(
    controls(render),
    el("p", { class: "muted small" },
      `${list.length} moments. ✓ caught at the model's threshold · ≈ flagged only under another `,
      "category (Qwen) · ✗ missed · · not scored (outside the model's films or minutes). ",
      "A score on ✗ shows the best sentence's probability. Click a row or its ▸ button for the transcript, audio and evidence."),
    el("div", { class: "table-wrap" }, el("table", { class: "events" },
      el("thead", {}, head), el("tbody", {}, body))));
  focusEvent = null;
  focus?.focus();
}
