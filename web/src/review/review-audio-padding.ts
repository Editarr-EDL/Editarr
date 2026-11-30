import type { ReviewFilter } from "../api/api-review-types";
import type { SavedReviewResult } from "./review-results";

export const FALLBACK_REVIEW_AUDIO_PADDING_SECONDS = 0.1;

export type ReviewCueRange = Pick<ReviewFilter, "start_seconds" | "end_seconds">;
type Timing = ReviewCueRange & Pick<ReviewFilter, "source" | "audio_padding_eligible">;

/** A finite detected audio range can expand within the playable media. */
export function isAudioPaddingEligible(filter: Timing): filter is Timing & { end_seconds: number } {
  return filter.source === "audio" && filter.audio_padding_eligible === true
    && filter.end_seconds !== null && Number.isFinite(filter.end_seconds);
}

/** Project raw cue times to Review's padded range without modifying the cue. */
export function reviewAudioPaddedRange(filter: Timing, padding: number, duration?: number | null): ReviewCueRange {
  if (!isAudioPaddingEligible(filter)) return filter;
  const end = padding + filter.end_seconds;
  return {
    start_seconds: Math.max(0, filter.start_seconds - padding),
    end_seconds: duration != null && duration > 0 ? Math.min(duration, end) : end,
  };
}

/** Show the padded range over the original grouping so a padding edit keeps cue editors stable. */
export function reviewAudioResultTiming(result: SavedReviewResult, ranges: Map<string, ReviewCueRange>): SavedReviewResult {
  const detected = result.filters.filter((filter) => ranges.has(filter.id));
  if (!detected.length) return result;
  const timings = result.filters.map((filter) => ranges.get(filter.id) ?? filter);
  return {
    ...result,
    startSeconds: Math.min(...timings.map((range) => range.start_seconds)),
    endSeconds: Math.max(...timings.map((range) => range.end_seconds ?? range.start_seconds + 1)),
    detectedAudioRange: {
      start: Math.min(...detected.map((filter) => filter.start_seconds)),
      end: Math.max(...detected.map((filter) => filter.end_seconds ?? filter.start_seconds)),
      multiple: detected.length > 1,
    },
  };
}
