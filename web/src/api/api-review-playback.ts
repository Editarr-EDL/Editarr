import { apiRequest, jsonApi, responseError } from "./api-transport";
import { runtimeApiBasePath } from "../shared/runtime-urls";

export type PlaybackQuality = 480 | 720 | 1080 | null;

export interface ReviewPlaybackAudioTrack {
  /** Jellyfin's stream index of the track. */
  index: number;
  label: string;
  language: string | null;
  is_default: boolean;
}

export interface ReviewPlaybackStarted {
  session_id: string;
  /** Stream playlist path relative to the API base path. */
  stream_path: string;
  duration_seconds: number | null;
  audio_tracks: ReviewPlaybackAudioTrack[];
  /** The audio track the stream plays, or null when Jellyfin does not say. */
  audio_stream_index: number | null;
}

const sessionPath = (sessionId: string) => `${runtimeApiBasePath()}/review-playback/${encodeURIComponent(sessionId)}`;

/** Start a Jellyfin transcode of a saved review's media for its owner.
 * @param audioStreamIndex Jellyfin audio stream to play, or null for Jellyfin's choice.
 */
export function startReviewPlayback(reviewId: string, maxHeight: PlaybackQuality, audioStreamIndex: number | null = null): Promise<ReviewPlaybackStarted> {
  return jsonApi(`${runtimeApiBasePath()}/reviews/${encodeURIComponent(reviewId)}/playback`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ max_height: maxHeight, audio_stream_index: audioStreamIndex }),
  }, "Unable to start playback");
}

/** The browser URL of a started session's master playlist. */
export function reviewPlaybackUrl(started: ReviewPlaybackStarted): string {
  return `${runtimeApiBasePath()}/${started.stream_path}`;
}

/** Keep the session alive and report the position to Jellyfin. */
export async function reportReviewPlayback(sessionId: string, positionSeconds: number, paused: boolean): Promise<void> {
  const response = await apiRequest(`${sessionPath(sessionId)}/progress`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ position_seconds: Math.max(0, positionSeconds), paused }),
  });
  if (!response.ok) throw await responseError(response, "Playback session ended");
}

/** End the session and its Jellyfin transcode; `unloading` lets the request outlive the page. */
export async function stopReviewPlayback(sessionId: string, unloading = false): Promise<void> {
  await apiRequest(sessionPath(sessionId), { method: "DELETE", keepalive: unloading });
}
