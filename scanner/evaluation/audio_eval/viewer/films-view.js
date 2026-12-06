// Per-film recall for each model, plus transcription details.

import { acc, el, filmsInScope, formatTime, models, num, outcome, pct, state } from "./state.js";

export function renderFilms(section) {
  const head = el("tr", {}, el("th", {}, "Film"), el("th", {}, "Tagged"),
    el("th", {}, "Runtime"), el("th", {}, "Transcript"),
    models().map((model) => el("th", { class: "model-col", title: model.display_name }, model.id)));
  const body = filmsInScope().map((film) => {
    const total = film.events.length;
    const counts = Object.fromEntries(state.summary.tags.map((tag) => [
      tag, film.events.filter((event) => event.tag === tag).length]));
    const offset = film.offset_s ? ` · offset ${film.offset_s}s` : "";
    const durationNote = film.ground_truth_duration_s && film.duration_s
      ? ` (dataset ${formatTime(film.ground_truth_duration_s)})` : "";
    return el("tr", {},
      el("td", {}, el("strong", {}, film.title), el("div", { class: "muted small" },
        `${film.year} · ${film.imdb_id}${offset}`)),
      el("td", { class: "num" }, total, el("div", { class: "muted small" },
        Object.entries(counts).map(([tag, count]) => `${count} ${tag.replace("sexual_", "").replace("sexually_", "")}`)
          .join(" · "))),
      el("td", { class: "num" }, formatTime(film.duration_s), el("small", {}, durationNote)),
      el("td", { class: "small" }, film.transcriber ?? "not transcribed",
        el("div", { class: "muted" }, film.transcribe_s ? `${num(film.transcribe_s, 1)} s · ` : "",
          `${film.segments} segments`,
          film.audio_track ? ` · track ${film.audio_track.stream_index} ${film.audio_track.language ?? ""}` : "")),
      models().map((model) => {
        const caught = film.events.filter(
          (event) => outcome(model, event.models[model.id]).state === "caught").length;
        const recall = total ? caught / total : null;
        if (!acc(model).films.includes(film.imdb_id)) return el("td", { class: "muted" }, "not run");
        return el("td", { class: "num heat", style: `--heat:${recall ?? 0}` },
          total ? pct(recall) : "–", total ? el("small", {}, ` ${caught}/${total}`) : null);
      }));
  });
  section.replaceChildren(
    el("p", { class: "muted small" }, "Recall per film at each model's selected threshold ",
      "(set on the Models tab)."),
    el("div", { class: "table-wrap" }, el("table", { class: "films" },
      el("thead", {}, head), el("tbody", {}, body))));
}
