import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  startReviewPlayback: vi.fn(),
  stopReviewPlayback: vi.fn(async () => {}),
  reportReviewPlayback: vi.fn(async () => {}),
  reviewPlaybackUrl: vi.fn(() => "/api/review-playback/s1/stream/master.m3u8"),
}));
vi.mock("../../api/api-review-playback", () => api);
const hlsErrors = vi.hoisted(() => [] as ((event: string, data: { fatal: boolean }) => void)[]);
vi.mock("hls.js/light", () => {
  class Hls {
    static isSupported() { return true; }
    static Events = { ERROR: "error" };
    on(_event: string, handler: (event: string, data: { fatal: boolean }) => void) { hlsErrors.push(handler); }
    loadSource() {}
    attachMedia() {}
    destroy() {}
  }
  return { default: Hls };
});

import { useReviewPlaybackSession } from "./use-review-playback";

describe("review playback session", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    hlsErrors.length = 0;
    api.startReviewPlayback.mockResolvedValue({ session_id: "s1", stream_path: "x", duration_seconds: 60,
      audio_tracks: [{ index: 1, label: "English", language: "eng", is_default: true }, { index: 2, label: "Spanish", language: "spa", is_default: false }],
      audio_stream_index: 1 });
  });

  it("restarts on a new quality or audio track and stops the session when the player closes", async () => {
    const video = document.createElement("video");
    const { result, rerender, unmount } = renderHook(({ quality, audio }) => useReviewPlaybackSession("review", quality, audio, video),
      { initialProps: { quality: 1080 as 1080 | 720, audio: null as number | null } });
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    expect(result.current.audio.tracks.map((track) => track.index)).toEqual([1, 2]);
    rerender({ quality: 720, audio: null });
    expect(api.stopReviewPlayback).toHaveBeenCalledWith("s1", false);
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenLastCalledWith("review", 720, null));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    rerender({ quality: 720, audio: 2 });
    expect(result.current.audio.tracks).toHaveLength(2);
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenLastCalledWith("review", 720, 2));
    unmount();
    expect(api.stopReviewPlayback).toHaveBeenCalledTimes(3);
  });

  it("keeps the pending resume until a replacement stream loads", async () => {
    const video = document.createElement("video");
    const play = vi.spyOn(video, "play").mockResolvedValue(undefined);
    let paused = true;
    Object.defineProperty(video, "paused", { configurable: true, get: () => paused });
    const seeks: number[] = [];
    let time = 0;
    Object.defineProperty(video, "currentTime", { configurable: true, get: () => time, set: (value: number) => { seeks.push(value); time = value; } });
    const { result, rerender } = renderHook(({ quality }) => useReviewPlaybackSession("review", quality, null, video),
      { initialProps: { quality: 1080 as 1080 | 720 | 480 } });
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    video.dispatchEvent(new Event("loadedmetadata"));
    time = 30;
    paused = false;
    rerender({ quality: 720 });
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenLastCalledWith("review", 720, null));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    // The 720p stream is still loading: its reset position must not replace the pending resume.
    time = 0;
    paused = true;
    rerender({ quality: 480 });
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenLastCalledWith("review", 480, null));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    video.dispatchEvent(new Event("loadedmetadata"));
    expect(seeks).toEqual([30]);
    expect(play).toHaveBeenCalledTimes(1);

    // A loaded stream's own position becomes the next resume.
    time = 45;
    rerender({ quality: 720 });
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenCalledTimes(4));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    video.dispatchEvent(new Event("loadedmetadata"));
    expect(seeks).toEqual([30, 45]);
  });

  it("reports play and pause to Jellyfin as they happen, not only on the keepalive", async () => {
    const video = document.createElement("video");
    let paused = true;
    Object.defineProperty(video, "paused", { configurable: true, get: () => paused });
    Object.defineProperty(video, "currentTime", { configurable: true, get: () => 12 });
    const { result, unmount } = renderHook(() => useReviewPlaybackSession("review", 1080, null, video));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    paused = false;
    video.dispatchEvent(new Event("playing"));
    expect(api.reportReviewPlayback).toHaveBeenLastCalledWith("s1", 12, false);
    paused = true;
    video.dispatchEvent(new Event("pause"));
    expect(api.reportReviewPlayback).toHaveBeenLastCalledWith("s1", 12, true);
    unmount();
    video.dispatchEvent(new Event("playing"));
    expect(api.reportReviewPlayback).toHaveBeenCalledTimes(2);
  });

  it("stops the session and keepalive on a fatal stream error, and retry starts a new session", async () => {
    const setInterval = vi.spyOn(window, "setInterval");
    const clearInterval = vi.spyOn(window, "clearInterval");
    const video = document.createElement("video");
    const { result } = renderHook(() => useReviewPlaybackSession("review", 1080, null, video));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    const keepaliveId = setInterval.mock.results.at(-1)!.value;
    const keepalive = setInterval.mock.calls.at(-1)![0] as () => void;

    hlsErrors.at(-1)!("error", { fatal: false });
    expect(api.stopReviewPlayback).not.toHaveBeenCalled();
    act(() => hlsErrors.at(-1)!("error", { fatal: true }));
    expect(result.current.status.kind).toBe("error");
    expect(api.stopReviewPlayback).toHaveBeenCalledWith("s1", false);
    expect(clearInterval).toHaveBeenCalledWith(keepaliveId);
    keepalive();
    expect(api.reportReviewPlayback).not.toHaveBeenCalled();

    act(() => result.current.retry());
    await waitFor(() => expect(api.startReviewPlayback).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(result.current.status.kind).toBe("ready"));
    expect(api.stopReviewPlayback).toHaveBeenCalledTimes(1);
  });
});
