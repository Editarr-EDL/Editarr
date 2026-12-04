import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import type { PlaybackQuality } from "../../api/api-review-playback";
import { useMcfRegistry } from "../../shared/mcf-registry";
import { readUserValue, writeUserValue } from "../../shared/user-storage";
import { useModalFocus } from "../../ui/use-modal-focus";
import { ReviewConflict } from "../review-conflict";
import { isManualReviewFilter } from "../review-draft";
import { validManualDraft } from "../review-manual-draft";
import type { useSavedReviewWorkspace } from "../review-workspace-state";
import { InteractiveFilterEditor } from "./interactive-filter-editor";
import { InteractiveFilterList } from "./interactive-filter-list";
import { filterTypeOf, fixedTypeNote } from "./interactive-filter-type";
import { clampWindow, formatTimecode } from "./interactive-model";
import { InteractivePlayer } from "./interactive-player";
import { TheaterOverlay } from "./interactive-theater";
import { InteractiveTimeline } from "./interactive-timeline";
import { useInteractiveReview } from "./use-interactive-review";
import type { AutosaveState } from "./use-review-autosave";
import { useReviewAutosave } from "./use-review-autosave";
import { useReviewPlaybackSession } from "./use-review-playback";

type Workspace = ReturnType<typeof useSavedReviewWorkspace>;

const QUALITY_KEY = "review-playback-quality";
const AUDIO_KEY = "review-playback-audio";
const ZOOMS = [{ label: "Whole film", seconds: null }, { label: "10 min", seconds: 600 }, { label: "1 min", seconds: 60 }, { label: "10 s", seconds: 10 }];

function storedQuality(): PlaybackQuality {
  const value = readUserValue(QUALITY_KEY);
  if (value === "original") return null;
  const height = Number(value);
  return height === 480 || height === 720 || height === 1080 ? height : 1080;
}

function storedAudio(key: string): number | null {
  const value = Number(readUserValue(key));
  return readUserValue(key) !== null && Number.isInteger(value) && value >= 0 ? value : null;
}

function SaveStatus({ state }: { state: AutosaveState }) {
  const text = {
    saved: "All changes saved", pending: "Unsaved changes…", saving: "Saving…", conflict: "Not saved: the review changed elsewhere",
    blocked: "message" in state ? `Not saved: ${state.message}` : "", failed: "message" in state ? `Not saved: ${state.message}` : "",
  }[state.kind];
  return <span className={`ir-save ${state.kind}`} role="status">{text}</span>;
}

/** Full-screen interactive review of a saved review: play the media, watch filters, and edit them with immediate saving.
 * @param workspace The saved review workspace; its selected review must belong to the signed-in user.
 * @param onClose Leave the interactive view.
 */
export function InteractiveReview({ workspace, onClose }: { workspace: Workspace; onClose: () => void }) {
  const selected = workspace.selected!;
  const root = useRef<HTMLDivElement>(null);
  // Focus the view itself, not its first button, so Space plays instead of pressing Close.
  const trapTab = useModalFocus(root, { initialFocus: "dialog" });
  const [video, setVideo] = useState<HTMLVideoElement | null>(null);
  const [quality, setQuality] = useState<PlaybackQuality>(storedQuality);
  const [theater, setTheater] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [follow, setFollow] = useState(true);
  const audioKey = `${AUDIO_KEY}:${workspace.item.id}:${workspace.mediaSourceId ?? ""}`;
  const [audioChoice, setAudioChoice] = useState<number | null>(() => storedAudio(audioKey));
  const { status, audio, retry } = useReviewPlaybackSession(selected.id, quality, audioChoice, video);
  const version = workspace.item.versions?.find((item) => item.id === workspace.mediaSourceId);
  const catalogDuration = version?.duration_seconds ?? workspace.item.duration_seconds ?? 0;
  const duration = (status.kind === "ready" && status.duration) || catalogDuration || 0;
  const review = useInteractiveReview(workspace, video, duration);
  const autosave = useReviewAutosave(workspace);
  const { registry, error: registryError } = useMcfRegistry();
  const locked = Boolean(workspace.conflict);
  const filtersEditable = workspace.access.field("filters") && !locked;
  const cuesEditable = workspace.access.field("cues") && !locked;
  const metadataEditable = workspace.access.field("metadata") && !locked;
  const requiredIds = new Set(selected.policy_required_filter_ids ?? []);
  const lockedSeverities = selected.policy_locked_severities ?? {};
  const { clock, editingFilter } = review;

  const changeAudio = (index: number) => { setAudioChoice(index); writeUserValue(audioKey, String(index)); };
  const changeQuality = (value: PlaybackQuality) => { setQuality(value); writeUserValue(QUALITY_KEY, value === null ? "original" : String(value)); };

  useEffect(() => {
    const onChange = () => setTheater(document.fullscreenElement === root.current && root.current !== null);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);
  const toggleTheater = () => {
    const element = root.current;
    if (theater) {
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
      setTheater(false);
    } else if (element?.requestFullscreen) {
      void element.requestFullscreen().then(() => setTheater(true)).catch(() => setTheater(true));
    } else setTheater(true);
  };

  const close = useCallback(() => {
    const draft = workspace.draft;
    const unfinished = draft?.newManualFilters.filter((filter) => !validManualDraft(filter)) ?? [];
    if (unfinished.length) {
      if (!window.confirm("Discard the new filter that has no category?")) return;
      workspace.setDraft((current) => current ? { ...current, newManualFilters: current.newManualFilters.filter(validManualDraft) } : current);
    }
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    onClose();
  }, [workspace, onClose]);

  const zoomTo = (seconds: number | null) => {
    if (seconds === null) review.setWindow(clampWindow(0, duration, duration));
    else review.setWindow(clampWindow(clock.time - seconds * 0.2, clock.time + seconds * 0.8, duration));
  };

  const togglePlay = () => { if (editingFilter && !review.editingUntyped) review.toggleRange(); else review.togglePlay(); };
  const saveStatus = <SaveStatus state={autosave} />;
  const listProps = {
    filters: review.filters, registry, padding: review.padding, duration, time: clock.time, playing: clock.playing,
    activeIds: review.activeIds, selectedId: review.selectedId, requiredIds, filtersEditable, cuesEditable,
    onSelect: review.selectFilter, onEdit: review.startEdit, onDelete: review.remove,
    onToggle: (id: string, enabled: boolean) => review.update(id, { selected: enabled }),
  };
  const timeline = (compact: boolean) => <InteractiveTimeline filters={review.filters} registry={registry} padding={review.padding}
    duration={duration} time={clock.time} playing={clock.playing} window={compact ? clampWindow(0, duration, duration) : review.window}
    onWindowChange={compact ? () => {} : review.setWindow} follow={!compact && follow} activeIds={review.activeIds}
    selectedId={review.selectedId} editingId={editingFilter?.id ?? null} range={review.range} cuesEditable={cuesEditable && !review.editingUntyped}
    compact={compact} onSeek={review.seek} onSelect={review.selectFilter} onEdit={review.startEdit}
    onRetime={(id, start, end) => { review.update(id, { start_seconds: start, end_seconds: end }); }} />;
  const editingRequired = Boolean(editingFilter && requiredIds.has(editingFilter.id));
  const typeNote = editingFilter && fixedTypeNote(editingFilter,
    review.editingUntyped || Boolean(workspace.draft && isManualReviewFilter(workspace.draft, editingFilter)), editingRequired);
  const editor = editingFilter && <InteractiveFilterEditor filter={editingFilter} isNew={review.editing?.isNew ?? false}
    type={review.editingUntyped ? null : filterTypeOf(editingFilter)} typeNote={typeNote}
    typeEditable={review.editingUntyped || (!typeNote && cuesEditable && filtersEditable)}
    onTypeChange={(type) => review.chooseType(editingFilter.id, type)}
    registry={registry} registryError={registryError} time={clock.time} duration={duration} rangePlaying={review.rangePlaying}
    rangeOptions={review.rangeOptions} severityLocked={Boolean(lockedSeverities[editingFilter.id])} required={editingRequired}
    metadataEditable={metadataEditable} cuesEditable={cuesEditable} filtersEditable={filtersEditable}
    onRangeOptionsChange={review.setRangeOptions} onToggleRange={review.toggleRange}
    onChange={(patch) => review.update(editingFilter.id, patch)} onSeek={review.seek}
    onDelete={() => review.remove(editingFilter.id)} onDone={review.finishEdit} />;
  const timelineBar = <div className="ir-timeline-bar">
    <span>Zoom</span>
    {ZOOMS.map((zoom) => <button key={zoom.label} type="button" className="btn-secondary compact-button" onClick={() => zoomTo(zoom.seconds)}>{zoom.label}</button>)}
    <label><input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} /> Follow playhead</label>
    <span className="ir-legend"><i className="mute" />Mute <i className="skip" />Skip · scroll to zoom · double-click a filter to edit</span>
  </div>;

  return createPortal(<div ref={root} className={`ir${theater ? " ir-theater" : ""}${editingFilter ? " ir-editing" : ""}`}
    role="dialog" aria-modal="true" aria-label="Interactive review" tabIndex={-1} onKeyDown={trapTab}>
    <header className="ir-head">
      <div className="ir-title"><h2>{workspace.draft?.name ?? selected.name}</h2><span>{workspace.item.name}</span></div>
      {saveStatus}
      {theater && <button type="button" className="btn-secondary compact-button" onClick={() => setDrawer((open) => !open)} aria-expanded={drawer}>
        ☰ All filters ({review.filters.length})</button>}
      <button type="button" className="btn-secondary compact-button" onClick={close}>Close</button>
    </header>
    {(workspace.conflict || review.editError) && <div className="ir-alerts">
      <ReviewConflict workspace={workspace} />
      {review.editError && <p className="form-error" role="alert">{review.editError}</p>}
    </div>}
    <div className="ir-body">
      <div className="ir-main">
        <InteractivePlayer setVideo={setVideo} status={status} clock={clock} duration={duration} registry={registry}
          enforce={review.enforce} active={review.active} editingFilter={editingFilter} rangePlaying={review.rangePlaying}
          quality={quality} theater={theater} cuesEditable={cuesEditable} onQualityChange={changeQuality}
          audioTracks={audio.tracks} audioStreamIndex={audio.selected} onAudioChange={changeAudio}
          onRetry={retry} onEnforceChange={review.setEnforce} onTogglePlay={togglePlay} onStep={review.step} onAdd={review.addFilter} onTheater={toggleTheater}
          overlay={theater && !editingFilter && <TheaterOverlay filters={review.filters} active={review.active} registry={registry}
            padding={review.padding} duration={duration} time={clock.time} requiredIds={requiredIds} filtersEditable={filtersEditable}
            cuesEditable={cuesEditable} onEdit={review.startEdit} onDelete={review.remove} onSeek={review.seek}
            onToggle={listProps.onToggle} />}
          scrubber={theater && !editingFilter && timeline(true)} />
        {(!theater || editingFilter) && <section className="ir-timeline" aria-label="Timeline">{timelineBar}{timeline(false)}</section>}
        {theater && editor}
      </div>
      {!theater && <aside className="ir-side">{editor || <InteractiveFilterList {...listProps} />}</aside>}
      {theater && drawer && !editingFilter && <aside className="ir-drawer"><InteractiveFilterList {...listProps} /></aside>}
    </div>
    {review.deleted && <div className="ir-toast" role="status">
      Deleted filter at {formatTimecode(review.deleted.row.start_seconds)}
      <button type="button" onClick={review.undoDelete}>Undo</button>
    </div>}
  </div>, document.body);
}
