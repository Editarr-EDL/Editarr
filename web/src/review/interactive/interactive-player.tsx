import type { ReactNode } from "react";

import type { McfRegistry } from "../../api/api-mcf-types";
import type { PlaybackQuality, ReviewPlaybackAudioTrack } from "../../api/api-review-playback";
import type { ReviewFilter } from "../../api/api-review-types";
import { classificationLabel, filterEnd, formatTimecode } from "./interactive-model";
import type { PlayerClock } from "./use-player-clock";
import type { PlaybackStatus } from "./use-review-playback";

const QUALITIES: { value: PlaybackQuality; label: string }[] = [
  { value: null, label: "Original" }, { value: 1080, label: "1080p" }, { value: 720, label: "720p" }, { value: 480, label: "480p" },
];

export interface PlayerProps {
  setVideo: (video: HTMLVideoElement | null) => void;
  status: PlaybackStatus;
  clock: PlayerClock;
  duration: number;
  registry: McfRegistry | null;
  enforce: boolean;
  active: ReviewFilter[];
  editingFilter: ReviewFilter | null;
  rangePlaying: boolean;
  quality: PlaybackQuality;
  theater: boolean;
  cuesEditable: boolean;
  onQualityChange: (quality: PlaybackQuality) => void;
  audioTracks: ReviewPlaybackAudioTrack[];
  audioStreamIndex: number | null;
  onAudioChange: (index: number) => void;
  /** Start a new playback session after an error. */
  onRetry: () => void;
  onEnforceChange: (enforce: boolean) => void;
  onTogglePlay: () => void;
  onStep: (seconds: number) => void;
  onAdd: () => void;
  onTheater: () => void;
  /** Extra overlay content, such as theater mode's filter cards. */
  overlay?: ReactNode;
  /** Content below the transport, such as theater mode's scrubber. */
  scrubber?: ReactNode;
}

/** The review video with filter status overlays and transport controls. */
export function InteractivePlayer(props: PlayerProps) {
  const { clock, editingFilter, registry, enforce } = props;
  const editing = Boolean(editingFilter);
  const label = (filter: ReviewFilter) => classificationLabel(registry, filter);
  const inside = editingFilter && clock.time >= editingFilter.start_seconds && clock.time < filterEnd(editingFilter, props.duration);
  return <div className="ipl">
    <div className={`ipl-stage${clock.playing ? "" : " paused"}`}>
      <video ref={props.setVideo} className="ipl-video" playsInline preload="auto" onClick={props.onTogglePlay} aria-label="Review video" />
      <div className="ipl-badges" aria-live="polite">
        {editing ? <span className="ipl-pill edit">Editing</span>
          : <span className={`ipl-pill ${enforce ? "on" : "off"}`}>{enforce ? "Filtered" : "Unfiltered"}</span>}
        {clock.muted && <span className="ipl-pill muted">Muted</span>}
        {!editing && !enforce && props.active.filter((filter) => filter.selected).map((filter) =>
          <span key={filter.id} className="ipl-pill ghost">Would {filter.edit_action}: {label(filter)}</span>)}
      </div>
      {clock.lastSkip && <div className="ipl-skip" role="status">Skipped {clock.lastSkip.seconds.toFixed(1)} s · {label(clock.lastSkip.filter)}</div>}
      {editingFilter && <div className="ipl-edit-banner">
        <b>{inside ? "● Inside filter" : "○ Outside filter"}</b> {formatTimecode(editingFilter.start_seconds, true)} → {formatTimecode(filterEnd(editingFilter, props.duration), true)}
        {props.rangePlaying && " · playing range"}
      </div>}
      {props.status.kind === "starting" && <div className="ipl-status">Starting Jellyfin playback…</div>}
      {props.status.kind === "error" && <div className="ipl-status error" role="alert">
        {props.status.message} <button type="button" className="btn-secondary compact-button" onClick={props.onRetry}>Retry</button>
      </div>}
      {props.overlay}
    </div>
    <div className="ipl-transport">
      <button type="button" className="icon-button" aria-label="Back 10 seconds" title="Back 10 s (Shift+←)" onClick={() => props.onStep(-10)}>↺10</button>
      <button type="button" className="icon-button ipl-play" aria-label={clock.playing ? "Pause" : "Play"} title="Play/Pause (Space)" onClick={props.onTogglePlay}>{clock.playing ? "❚❚" : "▶"}</button>
      <button type="button" className="icon-button" aria-label="Forward 10 seconds" title="Forward 10 s (Shift+→)" onClick={() => props.onStep(10)}>10↻</button>
      <span className="ipl-time">{formatTimecode(clock.time)} / {formatTimecode(props.duration)}</span>
      <span className="ipl-spacer" />
      <div className="ipl-segment" role="radiogroup" aria-label="Playback mode">
        {[true, false].map((value) => <button key={String(value)} type="button" role="radio" aria-checked={enforce === value}
          className={enforce === value ? "on" : ""} disabled={editing} onClick={() => props.onEnforceChange(value)}
          title={value ? "Mute and skip enabled filters" : "Play the original audio and video"}>{value ? "Filtered" : "Unfiltered"}</button>)}
      </div>
      {props.audioTracks.length > 1 && <label className="ipl-quality">Audio <select aria-label="Audio track"
        value={props.audioStreamIndex ?? ""} onChange={(event) => props.onAudioChange(Number(event.target.value))}>
        {props.audioStreamIndex === null && <option value="">Default</option>}
        {props.audioTracks.map((track) => <option key={track.index} value={track.index}>{track.label}</option>)}
      </select></label>}
      <label className="ipl-quality">Quality <select aria-label="Playback quality" value={props.quality ?? "original"}
        onChange={(event) => props.onQualityChange(event.target.value === "original" ? null : Number(event.target.value) as PlaybackQuality)}>
        {QUALITIES.map((option) => <option key={option.label} value={option.value ?? "original"}>{option.label}</option>)}
      </select></label>
      <button type="button" className="btn-primary compact-button" onClick={props.onAdd} disabled={editing || !props.cuesEditable} title="Add a filter at the playhead (N)">＋ Add filter</button>
      <button type="button" className="icon-button" onClick={props.onTheater} aria-pressed={props.theater}
        aria-label={props.theater ? "Exit theater mode" : "Theater mode"} title={props.theater ? "Exit theater mode" : "Theater mode (fullscreen)"}>{props.theater ? "⤡" : "⛶"}</button>
    </div>
    {props.scrubber}
  </div>;
}
