import { useEffect, useRef, useState } from "react";

import type { PlaybackQuality, ReviewPlaybackAudioTrack } from "../../api/api-review-playback";
import { reportReviewPlayback, reviewPlaybackUrl, startReviewPlayback, stopReviewPlayback } from "../../api/api-review-playback";

const KEEPALIVE_MS = 30_000;

export type PlaybackStatus = { kind: "starting" } | { kind: "ready"; duration: number | null } | { kind: "error"; message: string };

/** The media's audio tracks and the one playing; kept while a new session starts. */
export interface PlaybackAudio { tracks: ReviewPlaybackAudioTrack[]; selected: number | null }

type HlsModule = typeof import("hls.js");
let hlsModule: Promise<HlsModule> | null = null;
const loadHls = () => (hlsModule ??= import("hls.js"));

/** Play a saved review's media through a Jellyfin session for as long as the player is mounted.
 * Changing `quality` or `audioStreamIndex` restarts the session and resumes at the same position.
 * @param reviewId Saved review whose media version plays.
 * @param quality Maximum transcode height, or null for the source resolution.
 * @param audioStreamIndex Jellyfin audio stream to play, or null for Jellyfin's choice.
 * @param video The player element, once mounted.
 */
export function useReviewPlaybackSession(reviewId: string, quality: PlaybackQuality, audioStreamIndex: number | null,
  video: HTMLVideoElement | null): { status: PlaybackStatus; audio: PlaybackAudio } {
  const [status, setStatus] = useState<PlaybackStatus>({ kind: "starting" });
  const [audio, setAudio] = useState<PlaybackAudio>({ tracks: [], selected: null });
  const resumeAt = useRef({ position: 0, playing: false });

  useEffect(() => {
    if (!video) return;
    let cancelled = false;
    let sessionId: string | null = null;
    let destroy: (() => void) | null = null;
    let keepalive: number | undefined;
    let removeRestore: (() => void) | null = null;
    const { position, playing: wasPlaying } = resumeAt.current;
    setStatus({ kind: "starting" });
    const stop = (unloading = false) => { if (sessionId) void stopReviewPlayback(sessionId, unloading).catch(() => {}); sessionId = null; };
    const fail = (message: string) => { if (!cancelled) setStatus({ kind: "error", message }); };

    void (async () => {
      try {
        const started = await startReviewPlayback(reviewId, quality, audioStreamIndex);
        sessionId = started.session_id;
        if (cancelled) { stop(); return; }
        const url = reviewPlaybackUrl(started);
        const restore = () => {
          removeRestore = null;
          if (cancelled) return;
          if (position > 0) video.currentTime = position;
          if (wasPlaying) void video.play().catch(() => {});
        };
        video.addEventListener("loadedmetadata", restore, { once: true });
        removeRestore = () => video.removeEventListener("loadedmetadata", restore);
        const { default: Hls } = await loadHls();
        if (cancelled) return;
        if (Hls.isSupported()) {
          const hls = new Hls({ maxBufferLength: 30, backBufferLength: 60, xhrSetup: (xhr) => { xhr.withCredentials = true; } });
          hls.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) fail("The Jellyfin stream stopped. Try a lower quality or reload."); });
          hls.loadSource(url);
          hls.attachMedia(video);
          destroy = () => hls.destroy();
        } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
          video.src = url;
          destroy = () => { video.removeAttribute("src"); video.load(); };
        } else {
          fail("This browser cannot play HLS video.");
          return;
        }
        setStatus({ kind: "ready", duration: started.duration_seconds });
        setAudio({ tracks: started.audio_tracks, selected: started.audio_stream_index });
        keepalive = window.setInterval(() => {
          if (sessionId) void reportReviewPlayback(sessionId, video.currentTime, video.paused)
            .catch(() => fail("The playback session ended. Reload to continue."));
        }, KEEPALIVE_MS);
      } catch (reason) {
        fail(reason instanceof Error ? reason.message : "Unable to start playback.");
      }
    })();

    const onPageHide = () => stop(true);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      cancelled = true;
      resumeAt.current = { position: video.currentTime, playing: !video.paused };
      window.removeEventListener("pagehide", onPageHide);
      window.clearInterval(keepalive);
      removeRestore?.();
      destroy?.();
      stop();
    };
  }, [reviewId, quality, audioStreamIndex, video]);

  return { status, audio };
}
