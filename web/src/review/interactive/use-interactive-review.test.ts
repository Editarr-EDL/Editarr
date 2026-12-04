import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import type { SavedReview } from "../../api/api-review-types";
import { createReviewDraft, isReviewDraftDirty } from "../review-draft";
import { useInteractiveReview } from "./use-interactive-review";

const saved = {
  id: "r", name: "Review", revision: 1, filters: [], memberships: [], scans: [], mcf_document: {},
  synchronization: { start_seconds: 0, end_seconds: 100, end_mode: "before_credits" }, accepted_credits: null,
} as unknown as SavedReview;

function useHarness() {
  const [draft, setDraft] = useState(() => createReviewDraft(saved, saved.name));
  const workspace = { draft, setDraft, access: { field: () => true } } as unknown as Parameters<typeof useInteractiveReview>[0];
  return { draft, review: useInteractiveReview(workspace, null, 100) };
}

function addUntyped() {
  const harness = renderHook(useHarness);
  act(() => { harness.result.current.review.addFilter(); });
  return { ...harness, id: harness.result.current.review.editing!.id };
}

describe("adding a filter in the interactive review", () => {
  it("keeps an untyped filter out of the saved draft and ignores edits until a type is chosen", () => {
    const { result, id } = addUntyped();
    expect(result.current.review.editingUntyped).toBe(true);
    expect(result.current.review.filters.map((filter) => filter.id)).toEqual([id]);
    expect(result.current.draft.newManualFilters).toEqual([]);
    expect(isReviewDraftDirty(result.current.draft)).toBe(false);

    const start = result.current.review.editingFilter!.start_seconds;
    act(() => { result.current.review.update(id, { start_seconds: start + 5 }); });
    act(() => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "o", bubbles: true })); });
    expect(result.current.review.editingFilter).toMatchObject({ start_seconds: start, end_seconds: start + 2 });
  });

  it.each([
    ["audio", { source: "audio", edit_action: "mute", mcf_channel: "audio" }],
    ["visual", { source: "visual", edit_action: "skip", mcf_channel: "video" }],
  ] as const)("chooses %s with its action and channel", (type, expected) => {
    const { result, id } = addUntyped();
    act(() => { result.current.review.chooseType(id, type); });
    expect(result.current.review.editingUntyped).toBe(false);
    expect(result.current.draft.newManualFilters).toEqual([expect.objectContaining({ id, ...expected })]);
  });

  it("discards an untyped filter on Escape", () => {
    const { result } = addUntyped();
    act(() => { document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
    expect(result.current.review.editing).toBeNull();
    expect(result.current.review.filters).toEqual([]);
    expect(result.current.draft.newManualFilters).toEqual([]);
  });
});
