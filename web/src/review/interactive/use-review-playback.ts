import { useCallback, useEffect, useRef, useState } from "react";

import type { PlaybackQuality, ReviewPlaybackAudioTrack } from "../../api/api-review-playback";
import { reportReviewPlayback, reviewPlaybackUrl, startReviewPlayback, stopReviewPlayback } from "../../api/api-review-playback";

const KEEPALIVE_MS = 30_000;

export type PlaybackStatus = { kind: "starting" } | { kind: "ready"; duration: number | null } | { kind: "error"; message: string };

/** The media's audio tracks and the one playing; kept while a new session starts. */
export interface PlaybackAudio { tracks: ReviewPlaybackAudioTrack[]; selected: number | null }

type HlsModule = typeof import("hls.js");
let hlsModule: Promise<HlsModule> | null = null;
// The light build omits alternate audio, subtitle, and DRM support; the proxied Jellyfin stream
// muxes its single audio track and carries no subtitle renditions.
const loadHls = () => (hlsModule ??= import("hls.js/light"));

/** Play a saved review's media through a Jellyfin session for as long as the player is mounted.
 * Changing `quality` or `audioStreamIndex` restarts the session and resumes at the same position.
 * A terminal error stops the session; `retry` starts a new one.
 * @param reviewId Saved review whose media version plays.
 * @param quality Maximum transcode height, or null for the source resolution.
 * @param audioStreamIndex Jellyfin audio stream to play, or null for Jellyfin's choice.
 * @param video The player element, once mounted.
 */
export function useReviewPlaybackSession(reviewId: string, quality: PlaybackQuality, audioStreamIndex: number | null,
  video: HTMLVideoElement | null): { status: PlaybackStatus; audio: PlaybackAudio; retry: () => void } {
  const [status, setStatus] = useState<PlaybackStatus>({ kind: "starting" });
  const [audio, setAudio] = useState<PlaybackAudio>({ tracks: [], selected: null });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  // Where the next stream resumes; replaced only once a stream has loaded, so a stream
  // replaced before its metadata arrives cannot overwrite it with its reset position.
  const resumeAt = useRef({ position: 0, playing: false });

  useEffect(() => {
    if (!video) return;
    let cancelled = false;
    let ended = false;
    let loaded = false;
    let sessionId: string | null = null;
    let destroy: (() => void) | null = null;
    let keepalive: number | undefined;
    let removeListeners: (() => void) | null = null;
    const { position, playing: wasPlaying } = resumeAt.current;
    setStatus({ kind: "starting" });
    const stop = (unloading = false) => { if (sessionId) void stopReviewPlayback(sessionId, unloading).catch(() => {}); sessionId = null; };
    /** Show a terminal error and release the server session so it does not stay alive. */
    const fail = (message: string) => {
      if (cancelled) return;
      ended = true;
      window.clearInterval(keepalive);
      stop();
      setStatus({ kind: "error", message });
    };

    void (async () => {
      try {
        const started = await startReviewPlayback(reviewId, quality, audioStreamIndex);
        sessionId = started.session_id;
        if (cancelled) { stop(); return; }
        const url = reviewPlaybackUrl(started);
        const restore = () => {
          loaded = true;
          if (position > 0) video.currentTime = position;
          if (wasPlaying) void video.play().catch(() => {});
        };
        const nativeError = () => fail("The stream stopped. Try a lower quality or retry.");
        // Report play and pause at once so Jellyfin's dashboard follows the player between keepalives.
        const report = () => {
          if (sessionId) void reportReviewPlayback(sessionId, video.currentTime, video.paused)
            .catch(() => fail("The playback session ended. Retry to continue."));
        };
        video.addEventListener("loadedmetadata", restore, { once: true });
        video.addEventListener("playing", report);
        video.addEventListener("pause", report);
        removeListeners = () => {
          video.removeEventListener("loadedmetadata", restore);
          video.removeEventListener("error", nativeError);
          video.removeEventListener("playing", report);
          video.removeEventListener("pause", report);
        };
        const { default: Hls } = await loadHls();
        if (cancelled) return;
        if (Hls.isSupported()) {
          const hls = new Hls({ maxBufferLength: 30, backBufferLength: 60, xhrSetup: (xhr) => { xhr.withCredentials = true; } });
          hls.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) fail("The Jellyfin stream stopped. Try a lower quality or retry."); });
          hls.loadSource(url);
          hls.attachMedia(video);
          destroy = () => hls.destroy();
        } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
          video.addEventListener("error", nativeError);
          video.src = url;
          destroy = () => { video.removeAttribute("src"); video.load(); };
        } else {
          fail("This browser cannot play HLS video.");
          return;
        }
        if (ended) return;
        setStatus({ kind: "ready", duration: started.duration_seconds });
        setAudio({ tracks: started.audio_tracks, selected: started.audio_stream_index });
        keepalive = window.setInterval(report, KEEPALIVE_MS);
      } catch (reason) {
        fail(reason instanceof Error ? reason.message : "Unable to start playback.");
      }
    })();

    const onPageHide = () => stop(true);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      cancelled = true;
      if (loaded) resumeAt.current = { position: video.currentTime, playing: !video.paused };
      window.removeEventListener("pagehide", onPageHide);
      window.clearInterval(keepalive);
      removeListeners?.();
      destroy?.();
      stop();
    };
  }, [reviewId, quality, audioStreamIndex, video, attempt]);

  return { status, audio, retry };
}
