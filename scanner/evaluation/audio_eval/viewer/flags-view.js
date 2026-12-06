// Flags outside every tagged window: likely false positives, or speech the dataset tagged
// differently (marked when another language or sexual tag is nearby).

import { el, filmTitle, formatTime, models, num, state } from "./state.js";

let chosen = null;
let hideNearOther = false;

export function renderFlags(section, render) {
  const list = models();
  if (!list.length) {
    section.replaceChildren(el("p", {}, "No model results yet."));
    return;
  }
  chosen = list.some((model) => model.id === chosen) ? chosen : list[0].id;
  const model = list.find((candidate) => candidate.id === chosen);
  const flags = model.unmatched.filter((flag) => !hideNearOther || !flag.near_other_tag);
  const unmatchedTotal = model.default.flags - model.default.matched_flags;
  const films = Object.fromEntries(state.summary.films.map((film) => [film.imdb_id, film]));
  section.replaceChildren(
    el("div", { class: "controls" },
      el("label", {}, "Model ", el("select", {
        onchange: (event) => { chosen = event.target.value; render(); },
      }, list.map((candidate) => el("option", { value: candidate.id, selected: candidate.id === chosen },
        candidate.id)))),
      el("label", {}, el("input", { type: "checkbox", checked: hideNearOther,
        onchange: (event) => { hideNearOther = event.target.checked; render(); } }),
      " Hide flags near another language/sexual tag")),
    el("p", { class: "muted small" },
      `${unmatchedTotal} of ${model.default.flags} flags at the default threshold ` +
      `(${model.threshold}) fall outside every tagged window; ${model.unmatched_near_other_tag} ` +
      "of them overlap another tag such as profanity. Showing the highest-scoring " +
      `${model.unmatched.length}.`),
    el("div", { class: "table-wrap" }, el("table", { class: "flags" },
      el("thead", {}, el("tr", {}, el("th", {}, "Film"), el("th", {}, "Time"),
        el("th", {}, "Score"), el("th", {}, "Text"), el("th", {}, "Near other tag"), el("th", {}, ""))),
      el("tbody", {}, flags.map((flag) => {
        const film = films[flag.imdb_id];
        return el("tr", {},
          el("td", {}, filmTitle(flag.imdb_id)),
          el("td", { class: "time" }, formatTime(flag.start)),
          el("td", { class: "num" }, num(flag.score, 3)),
          el("td", {}, flag.text, flag.label ? el("small", { class: "muted" }, ` [${flag.label}]`) : null),
          el("td", {}, flag.near_other_tag ? "yes" : ""),
          el("td", {}, film?.preview ? el("audio", {
            controls: true, preload: "none", class: "mini",
            src: `${film.preview}#t=${Math.max(0, flag.start - 1)}` }) : null));
      })))));
}
