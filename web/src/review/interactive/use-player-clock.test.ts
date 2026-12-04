import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ReviewFilter } from "../../api/api-review-types";
import { usePlayerClock, type RangeLoop } from "./use-player-clock";

const mute = { id: "m", source: "audio", edit_action: "mute", selected: true, start_seconds: 50, end_seconds: 52 } as ReviewFilter;

/** A video element whose playback state the test controls. */
function fakeVideo(state: { paused: boolean; ended: boolean; currentTime: number }) {
  const video = document.createElement("video");
  for (const key of ["paused", "ended", "currentTime"] as const) {
    Object.defineProperty(video, key, { get: () => state[key], set: (value) => { (state as Record<string, unknown>)[key] = value; } });
  }
  Object.defineProperty(video, "seeking", { value: false });
  Object.defineProperty(video, "duration", { value: 60 });
  video.play = vi.fn(async () => { state.paused = false; state.ended = false; });
  video.pause = vi.fn(() => { state.paused = true; });
  return video;
}

let frames = new Map<number, FrameRequestCallback>();
let nextFrame = 0;
const runFrame = () => act(() => { const pending = [...frames.values()]; frames = new Map(); pending.forEach((callback) => callback(0)); });

describe("player clock", () => {
  beforeEach(() => {
    frames = new Map();
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => { frames.set(++nextFrame, callback); return nextFrame; });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  const options = (range: RangeLoop | null, onRangeEnd = () => {}) =>
    ({ filters: [mute], padding: 0, duration: 60, enforce: true, range, onRangeEnd });

  it("loops or ends a preview range that reaches the end of the media", () => {
    const state = { paused: true, ended: true, currentTime: 60 };
    const video = fakeVideo(state);
    const looping = renderHook(() => usePlayerClock(video, options({ start: 55, end: 60, loop: true, apply: null })));
    runFrame();
    expect(state.currentTime).toBe(55);
    expect(video.play).toHaveBeenCalled();
    looping.unmount();

    const onRangeEnd = vi.fn();
    Object.assign(state, { paused: true, ended: true, currentTime: 60 });
    renderHook(() => usePlayerClock(video, options({ start: 55, end: 60, loop: false, apply: null }, onRangeEnd)));
    runFrame();
    expect(onRangeEnd).toHaveBeenCalled();
  });

  it("pauses enforced playback when the page is hidden and enforces on timeupdate", () => {
    const state = { paused: false, ended: false, currentTime: 10 };
    const video = fakeVideo(state);
    renderHook(() => usePlayerClock(video, options(null)));
    state.currentTime = 51;
    act(() => { video.dispatchEvent(new Event("timeupdate")); });
    expect(video.muted).toBe(true);

    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(video.pause).toHaveBeenCalled();
    hidden.mockRestore();
  });
});
