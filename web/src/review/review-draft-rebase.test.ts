import { describe, expect, it } from "vitest";

import type { SavedReview } from "../api/api-review-types";
import { createReviewDraft, deleteReviewFilter, isReviewDraftDirty, replaceReviewDraftAfterSave, stageManualReviewFilter, updateReviewFilter } from "./review-draft";
import { rebaseReviewDraft } from "./review-draft-rebase";
import { removeFilter, restoreFilter } from "./interactive/use-interactive-review";

const filter = (id: string, start: number): SavedReview["filters"][number] => ({
  id, source_scan_id: "scan-1", source_finding_id: start, source: "audio", category: "language", subcategory: "swearing",
  severity: "medium", mcf_channel: "audio", mcf_comment: null, label: "word", details: null, group_key: null, link_id: null,
  start_seconds: start, end_seconds: start + 1, confidence: 1, edit_action: "mute", selected: true,
});

const review = {
  id: "review-1", repair: null, media_item_id: "media-1", target: { source: "jellyfin", item_id: "item-1", media_source_id: null },
  name: "Review", revision: 2, content_revision: 1, edl_content_revision: 1, mcf_content_revision: 1,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", exports: { exports: {} },
  mcf_document: { title: "Review", year: null, work_type: "movie", season: null, episode: null, source_url: null, imdb_url: null,
    release: null, comment: null, material_start_seconds: 0, material_end_seconds: 100 },
  synchronization: { start_seconds: 0, end_seconds: 100, end_mode: "before_credits" }, accepted_credits: null,
  memberships: [{ scan_id: "scan-1", role: "audio" }], scans: [],
  filters: [filter("a", 1), filter("b", 10), filter("c", 20)],
} as unknown as SavedReview;

const manualScan = { scan: { id: "manual", manual: true }, role: "both" };

const manual = { id: "m", source: "visual", category: "violence", subcategory: "gore", severity: null, mcf_channel: null,
  mcf_comment: null, label: null, details: null, group_key: null, link_id: null, start_seconds: 40, end_seconds: 42, edit_action: "skip" } as const;

describe("rebasing a draft after an in-flight save", () => {
  it("returns the saved draft when nothing changed during the save", () => {
    const sent = updateReviewFilter(createReviewDraft(review, review.name), "a", { severity: "high" });
    const fresh = replaceReviewDraftAfterSave(sent, { ...review, revision: 3 });
    expect(rebaseReviewDraft(sent, sent, fresh)).toBe(fresh);
  });

  it("keeps edits, deletions, and new filters made while saving", () => {
    const sent = stageManualReviewFilter(createReviewDraft(review, review.name), manual);
    const current = stageManualReviewFilter(
      updateReviewFilter(deleteReviewFilter(updateReviewFilter(sent, "a", { start_seconds: 1.5 }), "b"), "m", { severity: "high" }),
      { ...manual, id: "n", start_seconds: 50, end_seconds: 51 },
    );
    const saved = { ...review, revision: 3, filters: [...review.filters, { ...filter("m", 40), ...manual, source_scan_id: "manual" }] } as SavedReview;
    const rebased = rebaseReviewDraft(sent, current, replaceReviewDraftAfterSave(sent, saved));

    expect(rebased.revision).toBe(3);
    expect(rebased.filters.find((row) => row.id === "a")?.start_seconds).toBe(1.5);
    expect(rebased.filters.some((row) => row.id === "b")).toBe(false);
    expect(rebased.filters.find((row) => row.id === "m")?.severity).toBe("high");
    expect(rebased.newManualFilters.map((row) => row.id)).toEqual(["n"]);
  });

  it("keeps a saved filter restored by Undo while its deletion was saving", () => {
    const loaded = updateReviewFilter(createReviewDraft(review, review.name), "b", { severity: "high" });
    const { draft: sent, deleted } = removeFilter(loaded, "b");
    const current = restoreFilter(sent, deleted!);
    const saved = { ...review, revision: 3, filters: [filter("a", 1), filter("c", 20)] } as SavedReview;
    const rebased = rebaseReviewDraft(sent, current, replaceReviewDraftAfterSave(sent, saved));

    expect(rebased.filters.map((row) => row.id)).toEqual(["a", "b", "c"]);
    expect(rebased.filters[1].severity).toBe("high");
    expect(rebased.filterBases.b).toEqual(current.filterBases.b);
    expect(isReviewDraftDirty(rebased)).toBe(true);
  });

  it("keeps a manual filter's type change made during its first save", () => {
    const sent = stageManualReviewFilter(createReviewDraft(review, review.name), { ...manual, source: "audio", edit_action: "mute", mcf_channel: "audio" });
    const current = updateReviewFilter(sent, "m", { edit_action: "skip", source: "visual", mcf_channel: "video" });
    const savedManual = { ...filter("m", 40), ...manual, source: "audio", edit_action: "mute", source_scan_id: "manual" };
    const saved = { ...review, revision: 3, scans: [manualScan], filters: [...review.filters, savedManual] } as SavedReview;
    const rebased = rebaseReviewDraft(sent, current, replaceReviewDraftAfterSave(sent, saved));
    const row = rebased.filters.find((item) => item.id === "m")!;
    expect([row.source, row.edit_action, row.mcf_channel]).toEqual(["visual", "skip", "video"]);
  });

  it("keeps a saved manual filter's type change but never a detected filter's", () => {
    const savedManual = { ...filter("m", 40), ...manual, source: "audio", edit_action: "mute", source_scan_id: "manual" };
    const withManual = { ...review, scans: [manualScan], filters: [...review.filters, savedManual] } as SavedReview;
    const sent = createReviewDraft(withManual, review.name);
    const retype = { source: "visual", edit_action: "skip", mcf_channel: "video" } as const;
    const current = updateReviewFilter(updateReviewFilter(sent, "m", retype), "a", retype);
    const rebased = rebaseReviewDraft(sent, current, replaceReviewDraftAfterSave(sent, { ...withManual, revision: 3 }));
    expect(rebased.filters.find((item) => item.id === "m")).toMatchObject(retype);
    expect(rebased.filters.find((item) => item.id === "a")).toMatchObject({ source: "audio", edit_action: "skip" });
  });

  it("restores a new manual filter deleted during its first save as the saved row", () => {
    const sent = stageManualReviewFilter(createReviewDraft(review, review.name), manual);
    const edited = updateReviewFilter(sent, "m", { severity: "high" });
    const { draft: current, deleted } = removeFilter(edited, "m");
    const savedManual = { ...filter("m", 40), ...manual, source_scan_id: "manual", source_finding_id: 7 };
    const saved = { ...review, revision: 3, scans: [manualScan], filters: [filter("a", 1), filter("b", 10), savedManual, filter("c", 20)] } as SavedReview;
    const rebased = rebaseReviewDraft(sent, current, replaceReviewDraftAfterSave(sent, saved));
    expect(rebased.filters.some((row) => row.id === "m")).toBe(false);

    const undone = restoreFilter(rebased, deleted!);
    expect(undone.newManualFilters).toEqual([]);
    expect(undone.filters.map((row) => row.id)).toEqual(["a", "b", "m", "c"]);
    expect(undone.filters[2]).toMatchObject({ source_scan_id: "manual", source_finding_id: 7, severity: "high" });
    expect(undone.filterBases.m).toBeDefined();
    expect(isReviewDraftDirty(undone)).toBe(true);
    expect(isReviewDraftDirty(restoreFilter(rebaseReviewDraft(sent, removeFilter(sent, "m").draft,
      replaceReviewDraftAfterSave(sent, saved)), removeFilter(sent, "m").deleted!))).toBe(false);
  });

  it("ignores provenance changes on saved detected filters but not on manual ones", () => {
    const draft = stageManualReviewFilter(createReviewDraft(review, review.name), manual);
    const saved = updateReviewFilter(draft, "a", { source: "visual", source_scan_id: "other", start_seconds: 1.5 });
    expect(saved.filters.find((item) => item.id === "a")).toMatchObject({ source: "audio", source_scan_id: "scan-1", start_seconds: 1.5 });
    expect(updateReviewFilter(draft, "m", { source: "audio" }).newManualFilters[0].source).toBe("audio");
  });
});
