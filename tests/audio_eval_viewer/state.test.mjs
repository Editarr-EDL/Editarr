import assert from "node:assert/strict";
import test from "node:test";

import { filmRecall } from "../../scanner/evaluation/audio_eval/viewer/state.js";

test("film recall leaves out events outside the model's scored range", () => {
  const model = { id: "m", threshold: 0.5 };
  const events = [
    { models: { m: { score: 0.9, other: null } } },
    { models: { m: { score: 0.1, other: null } } },
    { models: { m: null } },
  ];
  assert.deepEqual(filmRecall(model, events), { caught: 1, total: 2, recall: 0.5 });
  assert.deepEqual(filmRecall(model, [events[2]]), { caught: 0, total: 0, recall: null });
});
