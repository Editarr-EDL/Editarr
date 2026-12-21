import { expect, it } from "vitest";

import { findLabel } from "./verification-cue-dialogue";

it("highlights the label only as a whole word or phrase", () => {
  const text = "Hello, what the hell?";
  expect(findLabel(text, "hell")).toEqual({ start: 16, end: 20 });
  expect(findLabel("Fuck you, fuck this table.", "fuck you fuck")).toEqual({ start: 0, end: 14 });
  expect(findLabel("Hello there.", "hell")).toBeNull();
  expect(findLabel(text, "")).toBeNull();
  // A repeated word could belong to any of several findings on one line.
  expect(findLabel("Hell, hell no.", "hell")).toBeNull();
});
