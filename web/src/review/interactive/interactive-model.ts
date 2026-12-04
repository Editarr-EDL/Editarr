import type { McfRegistry } from "../../api/api-mcf-types";
import type { ReviewFilter } from "../../api/api-review-types";
import { reviewAudioPaddedRange } from "../review-audio-padding";
import type { ManualFilterDraft } from "../review-manual-draft";

/** Frame step for fine nudges; Jellyfin's transcode does not report the source rate. */
export const FRAME_SECONDS = 1 / 24;
export const RANGE_LEAD_SECONDS = 2;
export const RESUME_BEFORE_SECONDS = 1;

const FAMILY_COLORS: Record<string, string> = {
  language: "#e0a83a", violence: "#e5534b", nudity: "#c678dd", sex: "#e06c9f", drugs: "#56b6c2",
  fear: "#7f8cff", discrimination: "#d19a66", commercial_content: "#98c379", dispensable_scenes: "#8a93a6",
};

export function familyColor(family: string | null): string {
  return (family && FAMILY_COLORS[family]) || "#6b7280";
}

/** The family and subcategory labels the registry gives a filter's classification. */
export function classificationLabel(registry: McfRegistry | null, filter: Pick<ReviewFilter, "category" | "subcategory">): string {
  if (!filter.category) return "Needs classification";
  const family = registry?.families.find((item) => item.token === filter.category);
  const subcategory = family?.categories.find((item) => item.token === filter.subcategory);
  return `${family?.label ?? filter.category} › ${subcategory?.label ?? filter.subcategory ?? "Choose a subcategory"}`;
}

export function filterEnd(filter: Pick<ReviewFilter, "start_seconds" | "end_seconds">, duration: number): number {
  return filter.end_seconds ?? Math.max(duration, filter.start_seconds);
}

/** The range a filter covers during playback, including the review's audio padding. */
export function playbackRange(filter: ReviewFilter, padding: number, duration: number): { start: number; end: number } {
  const range = reviewAudioPaddedRange(filter, padding, duration || null);
  return { start: range.start_seconds, end: filterEnd(range, duration) };
}

export function filtersAt(filters: ReviewFilter[], time: number, padding: number, duration: number): ReviewFilter[] {
  return filters.filter((filter) => {
    const range = playbackRange(filter, padding, duration);
    return time >= range.start && time < range.end;
  });
}

export interface Enforcement {
  muted: boolean;
  /** Where to jump to leave every enabled skip covering `time`, or null. */
  skipTo: number | null;
}

/** What local playback must do at `time` for the enabled filters, as Jellyfin clients do with an EDL. */
export function enforcementAt(filters: ReviewFilter[], time: number, padding: number, duration: number): Enforcement {
  const enabled = filters.filter((filter) => filter.selected);
  let muted = false;
  let skipTo: number | null = null;
  let cursor = time;
  // Chained or overlapping skips jump once to the end of the last one.
  for (let changed = true; changed;) {
    changed = false;
    for (const filter of enabled) {
      if (filter.edit_action !== "skip") continue;
      const range = playbackRange(filter, padding, duration);
      if (cursor >= range.start && cursor < range.end - 0.01) { cursor = range.end; skipTo = cursor; changed = true; }
    }
  }
  for (const filter of enabled) {
    if (filter.edit_action !== "mute") continue;
    const range = playbackRange(filter, padding, duration);
    if (time >= range.start && time < range.end) muted = true;
  }
  return { muted, skipTo };
}

export const snapToFrame = (seconds: number) => Math.round(seconds / FRAME_SECONDS) * FRAME_SECONDS;

/** Format seconds as H:MM:SS, with hundredths when `precise`. */
export function formatTimecode(seconds: number, precise = false): string {
  const hundredths = Math.max(0, precise ? Math.round(seconds * 100) : Math.floor(seconds) * 100);
  const whole = Math.floor(hundredths / 100);
  const pad = (value: number) => String(value).padStart(2, "0");
  const base = `${Math.floor(whole / 3600)}:${pad(Math.floor((whole % 3600) / 60))}:${pad(whole % 60)}`;
  return precise ? `${base}.${pad(hundredths % 100)}` : base;
}

/** Parse H:MM:SS(.ss), M:SS, or seconds; null for anything else. */
export function parseTimecode(text: string): number | null {
  const parts = text.trim().split(":");
  if (!parts.length || parts.length > 3 || parts.some((part) => !/^\d+(?:\.\d+)?$/.test(part))) return null;
  return parts.reduce((total, part) => total * 60 + Number(part), 0);
}

export interface TimeWindow { start: number; end: number }

export const MIN_WINDOW_SECONDS = 2;

/** Keep a window inside the media and at least `MIN_WINDOW_SECONDS` long. */
export function clampWindow(start: number, end: number, duration: number): TimeWindow {
  const total = Math.max(duration, MIN_WINDOW_SECONDS);
  const span = Math.min(Math.max(end - start, MIN_WINDOW_SECONDS), total);
  const from = Math.min(Math.max(0, start), total - span);
  return { start: from, end: from + span };
}

/** Zoom by `factor` around `anchor`, keeping the anchor at the same screen position. */
export function zoomWindow(window: TimeWindow, factor: number, anchor: number, duration: number): TimeWindow {
  const span = window.end - window.start;
  const ratio = span > 0 ? Math.min(1, Math.max(0, (anchor - window.start) / span)) : 0;
  const next = span * factor;
  return clampWindow(anchor - next * ratio, anchor - next * ratio + next, duration);
}

/** A window that shows a filter with context on both sides. */
export function focusWindow(start: number, end: number, duration: number): TimeWindow {
  const context = Math.max(3, (end - start) * 0.8);
  return clampWindow(start - context, end + context, duration);
}

const TICK_STEPS = [FRAME_SECONDS, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];

/** Evenly spaced tick times that fit `width` pixels with labels at least `minGap` apart. */
export function timelineTicks(window: TimeWindow, width: number, minGap = 72): { step: number; ticks: number[] } {
  const span = window.end - window.start;
  const step = TICK_STEPS.find((candidate) => (span / candidate) * minGap <= width) ?? 7200;
  const ticks: number[] = [];
  for (let tick = Math.ceil(window.start / step) * step; tick <= window.end + 1e-9; tick += step) ticks.push(tick);
  return { step, ticks };
}

/** An unclassified manual filter at the playhead, ready for the editor.
 * At the end of the media it starts on the last frame so it never ends past `duration`.
 */
export function newManualFilter(id: string, time: number, duration: number): ManualFilterDraft {
  const lastFrame = duration > 0 ? Math.max(0, duration - FRAME_SECONDS) : Infinity;
  const start = Math.min(Math.max(0, snapToFrame(time)), lastFrame);
  const end = duration > 0 ? Math.min(duration, start + 2) : start + 2;
  return {
    id, source: "audio", category: null, subcategory: null, severity: null, mcf_channel: "audio", mcf_comment: null,
    label: null, details: null, group_key: null, start_seconds: start, end_seconds: end,
    confidence: null, edit_action: "mute", selected: true,
  };
}

/** What a filter covers: an audible word or sound, or something seen on screen. */
export type FilterType = "audio" | "visual";

/** The fields a filter type sets together: audio filters mute and video filters skip. */
export function filterTypePatch(type: FilterType): Pick<ReviewFilter, "source" | "edit_action" | "mcf_channel"> {
  return type === "audio"
    ? { source: "audio", edit_action: "mute", mcf_channel: "audio" }
    : { source: "visual", edit_action: "skip", mcf_channel: "video" };
}
