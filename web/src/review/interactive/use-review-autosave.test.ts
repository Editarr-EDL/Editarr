import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createReviewDraft, reviewDraftContentKey, updateReviewFilter } from "../review-draft";
import type { SavedReview } from "../../api/api-review-types";
vi.mock("../review-draft", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../review-draft")>();
  return { ...actual, reviewDraftContentKey: vi.fn(actual.reviewDraftContentKey) };
});

import { AUTOSAVE_DELAY_MS, useReviewAutosave } from "./use-review-autosave";

const saved = {
  id: "r", name: "Review", revision: 1, filters: [{
    id: "a", source_scan_id: "s", source_finding_id: 1, source: "audio", category: "language", subcategory: "swearing",
    severity: "low", mcf_channel: null, mcf_comment: null, label: null, details: null, group_key: null,
    start_seconds: 1, end_seconds: 2, confidence: null, edit_action: "mute", selected: true,
  }], memberships: [], mcf_document: {}, synchronization: {}, accepted_credits: null,
} as unknown as SavedReview;

function workspace(overrides: Record<string, unknown> = {}) {
  const clean = createReviewDraft(saved, saved.name);
  return {
    draft: updateReviewFilter(clean, "a", { severity: "high" }), selected: saved, busy: false, conflict: null, error: null,
    save: vi.fn(async () => {}), invalidManualFilters: false, invalidDraftClassification: false, communityLoading: false,
    invalidAudioPadding: false, invalidMcfDocument: false, metadataSourceRequired: false, draftNameValidation: null,
    ...overrides,
  } as unknown as Parameters<typeof useReviewAutosave>[0];
}

describe("interactive review autosave", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("saves a valid edit once after a short pause and does not retry a failed draft", () => {
    const current = workspace();
    const { result, rerender } = renderHook(({ value }) => useReviewAutosave(value), { initialProps: { value: current } });
    expect(result.current.kind).toBe("pending");
    act(() => { vi.advanceTimersByTime(AUTOSAVE_DELAY_MS); });
    expect(current.save).toHaveBeenCalledTimes(1);

    rerender({ value: { ...current, busy: true } });
    // A refused save refreshes the draft's revision tokens, producing a new draft object
    // with the same content; that must not be saved again.
    const refreshed = { ...current.draft!, revision: 7, policy_revision: 3 };
    rerender({ value: { ...current, draft: refreshed, busy: false, error: "Server unavailable" } });
    act(() => { vi.advanceTimersByTime(AUTOSAVE_DELAY_MS * 3); });
    expect(current.save).toHaveBeenCalledTimes(1);
    expect(result.current).toEqual({ kind: "failed", message: "Server unavailable" });
  });

  it("serializes the draft only when it changes, not on playback-only renders", () => {
    const current = workspace();
    const { rerender } = renderHook(({ value }) => useReviewAutosave(value), { initialProps: { value: current } });
    vi.mocked(reviewDraftContentKey).mockClear();
    for (let frame = 0; frame < 5; frame += 1) rerender({ value: { ...current } });
    expect(reviewDraftContentKey).not.toHaveBeenCalled();
    rerender({ value: { ...current, draft: updateReviewFilter(current.draft!, "a", { severity: "low" }) } });
    expect(reviewDraftContentKey).toHaveBeenCalledTimes(1);
  });

  it("waits for an unclassified new filter instead of saving", () => {
    const current = workspace({ invalidManualFilters: true });
    const { result } = renderHook(() => useReviewAutosave(current));
    act(() => { vi.advanceTimersByTime(AUTOSAVE_DELAY_MS * 2); });
    expect(current.save).not.toHaveBeenCalled();
    expect(result.current.kind).toBe("blocked");
  });
});
