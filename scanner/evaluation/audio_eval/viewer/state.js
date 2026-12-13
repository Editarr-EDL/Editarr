// Shared state: the loaded summary and each model's chosen threshold.

export const state = {
  summary: null,
  thresholds: {},
  thresholdMode: "default",
  scope: "all",
};

/** Accuracy block for the chosen film scope: each model's own films, or the common set. */
export function acc(model) {
  return state.scope === "common" ? model.common : model;
}

/** Films (and, for the common scope, only the tags inside the shared range) in view. */
export function filmsInScope() {
  if (state.scope !== "common") return state.summary.films;
  const limits = state.summary.common_until_s || {};
  return state.summary.films
    .filter((film) => film.imdb_id in limits)
    .map((film) => {
      const until = limits[film.imdb_id];
      return until === null ? film
        : { ...film, events: film.events.filter((event) => event.window[1] <= until) };
    });
}

export function models() {
  return state.summary ? state.summary.models : [];
}

export function modelById(id) {
  return models().find((model) => model.id === id);
}

export function threshold(model) {
  return state.thresholds[model.id] ?? model.threshold;
}

/** The sweep point used for a model at its chosen threshold. */
export function point(model) {
  const t = threshold(model);
  return acc(model).sweep.reduce((best, candidate) =>
    Math.abs(candidate.threshold - t) < Math.abs(best.threshold - t) ? candidate : best);
}

export function setThresholdMode(mode) {
  state.thresholdMode = mode;
  for (const model of models()) {
    state.thresholds[model.id] = mode === "best" ? acc(model).best.threshold : model.threshold;
  }
}

/** Outcome of one tagged event for one model: caught, other (another category), missed. */
export function outcome(model, row) {
  if (!row) return { state: "none" };
  const caught = row.score !== null && row.score >= threshold(model);
  if (caught) return { state: "caught", row };
  if (row.other) return { state: "other", row };
  return { state: "missed", row };
}

/** Caught and scored events of one film for a model; events it did not score are left out. */
export function filmRecall(model, events) {
  const scored = events.filter((event) => event.models[model.id]);
  const caught = scored.filter(
    (event) => outcome(model, event.models[model.id]).state === "caught").length;
  return { caught, total: scored.length, recall: scored.length ? caught / scored.length : null };
}

/** Preview URL playing from film time `seconds`, on the preview's own (track) clock. */
export function previewSrc(film, seconds) {
  return `${film.preview}#t=${Math.max(0, seconds - (film.preview_offset_s || 0))}`;
}

export function formatTime(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

export function pct(value) {
  return value === null || value === undefined ? "–" : `${(value * 100).toFixed(1)}%`;
}

export function num(value, digits = 1, suffix = "") {
  if (value === null || value === undefined) return "–";
  return `${Number(value).toLocaleString(undefined, {
    maximumFractionDigits: digits, minimumFractionDigits: digits })}${suffix}`;
}

export function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function tagLabel(tag) {
  return tag.replaceAll("_", " ");
}

export function filmTitle(imdbId) {
  const film = state.summary.films.find((candidate) => candidate.imdb_id === imdbId);
  return film ? `${film.title} (${film.year})` : imdbId;
}
