import assert from "node:assert/strict";
import test from "node:test";

import { installFakeDom } from "./fake-dom.mjs";

const section = installFakeDom();
const { renderEvents, statusMatches } = await import(
  "../../scanner/evaluation/audio_eval/viewer/events-view.js");
const { renderModels } = await import("../../scanner/evaluation/audio_eval/viewer/models-view.js");
const { previewSrc, state } = await import("../../scanner/evaluation/audio_eval/viewer/state.js");

function model(id, recall) {
  const point = { threshold: 0.5, recall, caught: 1, events: 2, chance_recall: 0.1,
    recall_by_tag: {}, precision: 0.5, matched_flags: 1, flags: 2, f1: 0.5 };
  return {
    id, display_name: id, kind: "flags", threshold: 0.5, device: "cpu", source: "",
    films: ["tt1"], base_rate: 0.1, audio_hours: 1, sweep: [point], best: point, default: point,
    speed: { load_s: 1, inference_s: 1, x_realtime: 100, ms_per_unit: 1 },
    resources: { peak_rss_mb: 10, avg_cpu_cores: 1 },
  };
}

state.summary = {
  tags: ["sexual_reference"], base_rate: 0.1, models: [model("a", 0.5), model("b", 0.9)],
  films: [{ imdb_id: "tt1", title: "Film", preview: "audio/tt1.mp3", preview_offset_s: 2.5,
    events: [{ id: "e1", tag: "sexual_reference", start: 60, end: 60, window: [57, 69],
      transcript: [], models: { a: { score: 1, other: null }, b: null } }] }],
};
state.thresholds = { a: 0.5, b: 0.5 };

test("the chosen model's missed moments leave out moments it did not score", () => {
  assert.equal(statusMatches("model-missed", ["missed", "none"], "none"), false);
  assert.equal(statusMatches("model-missed", ["missed", "none"], "missed"), true);
  assert.equal(statusMatches("model-missed", ["other"], "other"), true);
  assert.equal(statusMatches("model-missed", ["caught"], "caught"), false);
});

test("previews seek on the audio track's clock", () => {
  assert.equal(previewSrc(state.summary.films[0], 60), "audio/tt1.mp3#t=57.5");
  assert.equal(previewSrc({ preview: "audio/tt2.mp3" }, 1), "audio/tt2.mp3#t=1");
  assert.equal(previewSrc(state.summary.films[0], 1), "audio/tt1.mp3#t=0");
});

test("event details open from a labelled, focusable toggle button", () => {
  const view = section();
  const render = () => renderEvents(view, render);
  render();
  let button = view.querySelector("tbody").querySelector("button");
  assert.equal(button.getAttribute("aria-expanded"), "false");
  assert.match(button.getAttribute("aria-label"), /^Show details: sexual reference at 1:00/);
  button.click();
  button = view.querySelector("tbody").querySelector("button");
  assert.equal(button.getAttribute("aria-expanded"), "true");
  assert.equal(view.querySelector("tbody").children.length, 2);
  assert.equal(document.activeElement, button);
  view.querySelector("tbody").children[0].click();
  assert.equal(view.querySelector("tbody").querySelector("button").getAttribute("aria-expanded"),
    "false");
});

test("model columns sort from header buttons that report aria-sort", () => {
  const view = section();
  const render = () => renderModels(view, render);
  render();
  const headers = () => view.querySelector("thead").querySelectorAll("th");
  const recall = () => headers().find((th) => th.textContent.startsWith("Recall (all tags)"));
  assert.equal(recall().getAttribute("aria-sort"), "descending");
  assert.equal(headers()[0].getAttribute("aria-sort"), "none");
  recall().querySelector("button").click();
  assert.equal(recall().getAttribute("aria-sort"), "ascending");
  assert.equal(document.activeElement, recall().querySelector("button"));
  const names = view.querySelector("tbody").children.map((row) => row.children[0].textContent);
  assert.match(names[0], /^a/);
});
