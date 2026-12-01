import { useEffect, useRef, useState } from "react";

import type { ReviewFilter } from "../../api/api-review-types";
import { enforcementAt } from "./interactive-model";

export interface RangeLoop {
  start: number;
  end: number;
  loop: boolean;
  /** Enforce this filter during the loop, or play it unfiltered when null. */
  apply: ReviewFilter | null;
}

export interface SkipNotice { filter: ReviewFilter; seconds: number; at: number }

export interface PlayerClock {
  time: number;
  playing: boolean;
  muted: boolean;
  lastSkip: SkipNotice | null;
}

interface ClockOptions {
  filters: ReviewFilter[];
  padding: number;
  duration: number;
  enforce: boolean;
  range: RangeLoop | null;
  onRangeEnd: () => void;
}

const FRAME_EPSILON = 1 / 60;
const SKIP_NOTICE_MS = 2500;

/** Track the playhead every animation frame and enforce filters locally, as Jellyfin clients do.
 * Skips apply only while playing so paused scrubbing can inspect a skipped range.
 * @param video The player element.
 * @param options Filters, padding, mode, and the active range loop.
 */
export function usePlayerClock(video: HTMLVideoElement | null, options: ClockOptions): PlayerClock {
  const [clock, setClock] = useState<PlayerClock>({ time: 0, playing: false, muted: false, lastSkip: null });
  const latest = useRef(options);
  latest.current = options;

  useEffect(() => {
    if (!video) return;
    let frame = 0;
    let lastSkip: SkipNotice | null = null;
    let previous: PlayerClock = { time: -1, playing: false, muted: false, lastSkip: null };
    const tick = () => {
      const { filters, padding, duration, enforce, range, onRangeEnd } = latest.current;
      const playing = !video.paused && !video.ended;
      let time = video.currentTime;
      const pool = range ? (range.apply ? [range.apply] : []) : enforce ? filters : [];
      const rule = enforcementAt(pool, time, padding, duration || video.duration || 0);
      if (playing && !video.seeking && rule.skipTo !== null) {
        const skipped = filters.find((filter) => filter.edit_action === "skip" && filter.selected
          && time >= filter.start_seconds && time < (filter.end_seconds ?? Infinity)) ?? range?.apply ?? null;
        if (skipped) lastSkip = { filter: skipped, seconds: rule.skipTo - time, at: performance.now() };
        video.currentTime = rule.skipTo;
        time = rule.skipTo;
      }
      if (range && playing && !video.seeking && time >= range.end) {
        if (range.loop) { video.currentTime = range.start; time = range.start; } else { video.pause(); onRangeEnd(); }
      }
      video.muted = rule.muted;
      if (lastSkip && performance.now() - lastSkip.at > SKIP_NOTICE_MS) lastSkip = null;
      const next = { time, playing, muted: rule.muted, lastSkip };
      if (Math.abs(next.time - previous.time) >= FRAME_EPSILON || next.playing !== previous.playing
        || next.muted !== previous.muted || next.lastSkip !== previous.lastSkip) {
        previous = next;
        setClock(next);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [video]);

  return clock;
}
