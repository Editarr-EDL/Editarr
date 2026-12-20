import { describe, expect, it } from "vitest";

import type { ReviewFilter } from "../../api/api-review-types";
import { createReviewDraft } from "../review-draft";
import { clampWindow, enforcementAt, filtersAt, FRAME_SECONDS, newManualFilter, parseTimecode, timelineTicks, zoomWindow } from "./interactive-model";
import { removeFilter, restoreFilter } from "./use-interactive-review";

const filter = (id: string, start: number, end: number | null, edit_action: "mute" | "skip", extra: Partial<ReviewFilter> = {}): ReviewFilter => ({
  id, source_scan_id: "scan", source_finding_id: 1, source: edit_action === "mute" ? "audio" : "visual", category: "language",
  subcategory: "swearing", severity: "low", mcf_channel: null, mcf_comment: null, label: null, details: null, group_key: null, link_id: null,
  start_seconds: start, end_seconds: end, confidence: null, edit_action, selected: true, ...extra,
});

describe("local filter enforcement", () => {
  it("jumps past chained skips once and mutes inside enabled mutes", () => {
    const filters = [filter("a", 10, 20, "skip"), filter("b", 19, 30, "skip"), filter("c", 40, 41, "mute")];
    expect(enforcementAt(filters, 12, 0, 100)).toEqual({ muted: false, skipTo: 30 });
    expect(enforcementAt(filters, 40.5, 0, 100)).toEqual({ muted: true, skipTo: null });
    expect(enforcementAt(filters, 35, 0, 100)).toEqual({ muted: false, skipTo: null });
  });

  it("ignores disabled filters and applies audio padding to eligible cues", () => {
    const padded = filter("p", 50, 51, "mute", { audio_padding_eligible: true });
    const disabled = filter("d", 60, 70, "skip", { selected: false });
    expect(enforcementAt([padded, disabled], 49.85, 0.2, 100).muted).toBe(true);
    expect(enforcementAt([padded, disabled], 65, 0.2, 100).skipTo).toBeNull();
    expect(filtersAt([padded, disabled], 65, 0.2, 100).map((item) => item.id)).toEqual(["d"]);
  });

  it("treats an open-ended filter as running to the end of the media", () => {
    expect(enforcementAt([filter("credits", 90, null, "skip")], 95, 0, 100).skipTo).toBe(100);
  });
});

describe("timeline math", () => {
  it("keeps zoomed windows inside the media around the anchor", () => {
    expect(clampWindow(-5, 5, 100)).toEqual({ start: 0, end: 10 });
    expect(zoomWindow({ start: 0, end: 100 }, 0.5, 50, 100)).toEqual({ start: 25, end: 75 });
    expect(zoomWindow({ start: 90, end: 100 }, 0.01, 95, 100).end - zoomWindow({ start: 90, end: 100 }, 0.01, 95, 100).start).toBe(2);
  });

  it("chooses readable tick spacing", () => {
    expect(timelineTicks({ start: 0, end: 6000 }, 800).step).toBe(600);
    expect(timelineTicks({ start: 10, end: 12 }, 800).step).toBe(0.25);
  });

  it("parses typed timecodes", () => {
    expect(parseTimecode("1:02:03.5")).toBe(3723.5);
    expect(parseTimecode("90")).toBe(90);
    expect(parseTimecode("1:xx")).toBeNull();
  });
});

describe("new manual filters", () => {
  it("stay within the media when added at or rounded to its end", () => {
    for (const time of [100, 99.99]) {
      const added = newManualFilter("m", time, 100);
      expect(added.start_seconds).toBeCloseTo(100 - FRAME_SECONDS);
      expect(added.end_seconds).toBe(100);
    }
    expect(newManualFilter("m", 10, 100)).toMatchObject({ start_seconds: 10, end_seconds: 12 });
  });
});

describe("deleting with undo", () => {
  it("restores scan and new manual filters where they were", () => {
    const base = createReviewDraft(null, "Review");
    const { link_id: _linkId, ...row } = filter("m", 5, 6, "mute");
    const manual = { ...row, category: null, subcategory: null };
    const draft = { ...base, filters: [filter("a", 1, 2, "mute"), filter("b", 3, 4, "skip")], newManualFilters: [manual] };
    const scan = removeFilter(draft, "a");
    expect(scan.draft.filters.map((row) => row.id)).toEqual(["b"]);
    expect(restoreFilter(scan.draft, scan.deleted!).filters.map((row) => row.id)).toEqual(["a", "b"]);
    const added = removeFilter(draft, "m");
    expect(added.draft.newManualFilters).toEqual([]);
    expect(restoreFilter(added.draft, added.deleted!).newManualFilters).toEqual([manual]);
  });
});
