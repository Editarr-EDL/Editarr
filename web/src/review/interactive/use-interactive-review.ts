import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { ReviewFilter } from "../../api/api-review-types";
import type { ReviewDraft } from "../review-draft";
import { deleteReviewFilter, updateReviewFilter } from "../review-draft";
import type { ManualFilterDraft } from "../review-manual-draft";
import { manualDraftRows, validManualDraft } from "../review-manual-draft";
import type { useSavedReviewWorkspace } from "../review-workspace-state";
import type { RangeOptions } from "./interactive-filter-editor";
import type { FilterType, TimeWindow } from "./interactive-model";
import {
  FRAME_SECONDS, RANGE_LEAD_SECONDS, RESUME_BEFORE_SECONDS, clampWindow, filterEnd, filterTypePatch, filtersAt, focusWindow, newManualFilter,
} from "./interactive-model";
import type { RangeLoop } from "./use-player-clock";
import { usePlayerClock } from "./use-player-clock";

type Workspace = ReturnType<typeof useSavedReviewWorkspace>;

export interface DeletedFilter {
  row: ReviewFilter;
  manual: ManualFilterDraft | null;
  base: ReviewDraft["filterBases"][string] | undefined;
  index: number;
}

const INITIAL_WINDOW_SECONDS = 600;
const UNDO_MS = 8000;

/** Remove a filter and keep what is needed to restore it exactly. */
export function removeFilter(draft: ReviewDraft, id: string): { draft: ReviewDraft; deleted: DeletedFilter | null } {
  const manualIndex = draft.newManualFilters.findIndex((filter) => filter.id === id);
  const index = manualIndex >= 0 ? manualIndex : draft.filters.findIndex((filter) => filter.id === id);
  if (index < 0) return { draft, deleted: null };
  const manual = manualIndex >= 0 ? draft.newManualFilters[manualIndex] : null;
  const row = manual ? manualDraftRows([manual])[0] : draft.filters[index];
  return { draft: deleteReviewFilter(draft, id), deleted: { row, manual, base: draft.filterBases[id], index } };
}

/** Put a deleted filter back where it was.
 * A new manual filter that a save persisted after its deletion returns as the saved row, keeping its edits,
 * so the next save does not submit its ID as new again. */
export function restoreFilter(draft: ReviewDraft, deleted: DeletedFilter): ReviewDraft {
  const savedIndex = deleted.manual ? draft.baselineState.filters.findIndex((filter) => filter.id === deleted.row.id) : -1;
  if (deleted.manual && savedIndex >= 0) {
    const saved = draft.baselineState.filters[savedIndex];
    const preceding = draft.baselineState.filters.slice(0, savedIndex).reverse()
      .find((row) => draft.filters.some((filter) => filter.id === row.id));
    const at = preceding ? draft.filters.findIndex((filter) => filter.id === preceding.id) + 1 : 0;
    const base = draft.baselineState.filterBases[saved.id];
    const filters = [...draft.filters];
    filters.splice(at, 0, saved);
    const restored = { ...draft, filters, filterBases: base ? { ...draft.filterBases, [saved.id]: base } : draft.filterBases };
    const edits = Object.fromEntries(Object.entries(deleted.manual).filter(([key, value]) => key !== "id" && value !== undefined
      && JSON.stringify(value) !== JSON.stringify((saved as unknown as Record<string, unknown>)[key])));
    return Object.keys(edits).length ? updateReviewFilter(restored, saved.id, edits) : restored;
  }
  if (deleted.manual) {
    const manual = [...draft.newManualFilters];
    manual.splice(Math.min(deleted.index, manual.length), 0, deleted.manual);
    return { ...draft, newManualFilters: manual };
  }
  const filters = [...draft.filters];
  filters.splice(Math.min(deleted.index, filters.length), 0, deleted.row);
  return {
    ...draft, filters,
    filterBases: deleted.base ? { ...draft.filterBases, [deleted.row.id]: deleted.base } : draft.filterBases,
  };
}

const newId = () => globalThis.crypto?.randomUUID?.() ?? `manual-${Date.now()}-${Math.random().toString(36).slice(2)}`;

/** State and actions of the interactive review: playback mode, editing, range testing, and undo.
 * A new filter stays local and out of the draft, so it is neither shown as an edit nor saved,
 * until its type (audio or video) is chosen.
 * @param workspace The saved review workspace whose draft is edited.
 * @param video The player element.
 * @param mediaDuration Duration from the playback session or catalog.
 */
export function useInteractiveReview(workspace: Workspace, video: HTMLVideoElement | null, mediaDuration: number) {
  const draft = workspace.draft!;
  const { setDraft } = workspace;
  const [pending, setPending] = useState<ManualFilterDraft | null>(null);
  const filters = useMemo(() => [...draft.filters, ...manualDraftRows(pending ? [...draft.newManualFilters, pending] : draft.newManualFilters)],
    [draft.filters, draft.newManualFilters, pending]);
  const padding = draft.audioPaddingSeconds;
  const [enforce, setEnforce] = useState(true);
  const [editing, setEditing] = useState<{ id: string; isNew: boolean } | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [rangeOptions, setRangeOptions] = useState<RangeOptions>({ lead: true, apply: false, loop: true });
  const [rangePlaying, setRangePlaying] = useState(false);
  const [deleted, setDeleted] = useState<DeletedFilter | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const duration = mediaDuration || video?.duration || 0;
  const [window, setWindow] = useState<TimeWindow>(() => clampWindow(0, INITIAL_WINDOW_SECONDS, duration || INITIAL_WINDOW_SECONDS));
  const editingFilter = editing ? filters.find((filter) => filter.id === editing.id) ?? null : null;
  const editingUntyped = Boolean(editing && pending?.id === editing.id);
  const pendingId = useRef<string | null>(null);
  pendingId.current = pending?.id ?? null;

  const range: RangeLoop | null = useMemo(() => {
    if (!rangePlaying || !editingFilter) return null;
    const lead = rangeOptions.lead ? RANGE_LEAD_SECONDS : 0;
    return {
      start: Math.max(0, editingFilter.start_seconds - lead),
      end: Math.min(duration || Infinity, filterEnd(editingFilter, duration) + lead),
      loop: rangeOptions.loop,
      apply: rangeOptions.apply ? editingFilter : null,
    };
  }, [rangePlaying, editingFilter, rangeOptions, duration]);

  const clock = usePlayerClock(video, {
    filters, padding, duration, enforce: enforce && !editing, range, onRangeEnd: () => setRangePlaying(false),
  });
  const active = useMemo(() => filtersAt(filters, clock.time, padding, duration), [filters, clock.time, padding, duration]);
  const activeKey = active.map((filter) => filter.id).join();
  const activeIds = useMemo(() => new Set(activeKey ? activeKey.split(",") : []), [activeKey]);

  useEffect(() => {
    if (duration > 0) setWindow((current) => clampWindow(current.start, current.end, duration));
  }, [duration]);

  const seek = useCallback((time: number) => {
    if (!video) return;
    video.currentTime = Math.min(Math.max(0, time), duration || Infinity);
  }, [video, duration]);

  const togglePlay = () => {
    if (!video) return;
    if (video.paused) void video.play().catch(() => {}); else video.pause();
  };

  const update = useCallback((id: string, patch: Partial<ReviewFilter>) => {
    // A filter without a type is not editable yet.
    if (id === pendingId.current) return;
    setDraft((current) => current ? updateReviewFilter(current, id, patch) : current);
  }, [setDraft]);

  /** Set a filter's type, with the action and MCF channel it implies; a new filter joins the draft. */
  const chooseType = (id: string, type: FilterType) => {
    const patch = filterTypePatch(type);
    if (pending?.id !== id) { update(id, patch); return; }
    const typed = { ...pending, ...patch };
    setDraft((current) => current ? { ...current, newManualFilters: [...current.newManualFilters, typed] } : current);
    setPending(null);
  };

  const discardPending = () => {
    setPending(null);
    setEditing(null);
    setRangePlaying(false);
    setEditError(null);
  };

  const startEdit = (id: string) => {
    const filter = filters.find((item) => item.id === id);
    if (!filter) return;
    if (pending && pending.id !== id) setPending(null);
    video?.pause();
    setRangePlaying(false);
    setEditError(null);
    setEditing({ id, isNew: false });
    setSelectedId(id);
    const end = filterEnd(filter, duration);
    if (clock.time < filter.start_seconds - 3 || clock.time > end + 3) seek(filter.start_seconds);
    setWindow(focusWindow(filter.start_seconds, end, duration));
  };

  const addFilter = () => {
    video?.pause();
    const id = newId();
    const manual = newManualFilter(id, clock.time, duration);
    setPending(manual);
    setRangePlaying(false);
    setEditError(null);
    setEditing({ id, isNew: true });
    setSelectedId(id);
    setWindow(focusWindow(manual.start_seconds, manual.end_seconds ?? manual.start_seconds, duration));
  };

  const finishEdit = () => {
    if (!editing) return;
    if (editingUntyped) { discardPending(); return; }
    const manual = draft.newManualFilters.find((filter) => filter.id === editing.id);
    if (manual && !validManualDraft(manual)) {
      setEditError("Choose a category and subcategory, or delete this filter.");
      return;
    }
    const filter = editingFilter;
    setRangePlaying(false);
    setEditing(null);
    setEditError(null);
    if (filter) seek(Math.max(0, filter.start_seconds - RESUME_BEFORE_SECONDS));
    void video?.play().catch(() => {});
  };

  const remove = (id: string) => {
    if (pending?.id === id) { discardPending(); return; }
    const { deleted: removed } = removeFilter(draft, id);
    setDraft((current) => current ? deleteReviewFilter(current, id) : current);
    if (editing?.id === id) { setEditing(null); setRangePlaying(false); setEditError(null); }
    if (selectedId === id) setSelectedId(null);
    setDeleted(removed);
  };

  const undoDelete = () => {
    const value = deleted;
    if (!value) return;
    setDraft((current) => current ? restoreFilter(current, value) : current);
    setDeleted(null);
  };

  useEffect(() => {
    if (!deleted) return;
    const timer = globalThis.setTimeout(() => setDeleted(null), UNDO_MS);
    return () => globalThis.clearTimeout(timer);
  }, [deleted]);

  const toggleRange = () => {
    if (!editingFilter || !video || editingUntyped) return;
    if (rangePlaying) { video.pause(); setRangePlaying(false); return; }
    const lead = rangeOptions.lead ? RANGE_LEAD_SECONDS : 0;
    seek(editingFilter.start_seconds - lead);
    setRangePlaying(true);
    void video.play().catch(() => {});
  };

  const selectFilter = (id: string) => {
    const filter = filters.find((item) => item.id === id);
    setSelectedId(id);
    if (filter && !editing) seek(Math.max(0, filter.start_seconds - RESUME_BEFORE_SECONDS));
  };

  const step = (delta: number) => {
    if (editing) { video?.pause(); setRangePlaying(false); }
    seek(clock.time + delta);
  };

  const actions = useRef({ togglePlay, toggleRange, step, addFilter, startEdit, finishEdit, remove, setEditing });
  actions.current = { togglePlay, toggleRange, step, addFilter, startEdit, finishEdit, remove, setEditing };
  const state = useRef({ editingFilter, editingUntyped, active, selectedId, time: clock.time, cuesEditable: workspace.access.field("cues") });
  state.current = { editingFilter, editingUntyped, active, selectedId, time: clock.time, cuesEditable: workspace.access.field("cues") };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      const run = actions.current;
      const { editingFilter: current, editingUntyped: untyped, active: now, selectedId: chosen, time, cuesEditable: editable } = state.current;
      const cuesEditable = editable && !untyped;
      const handled = (() => {
        switch (event.key) {
          case " ": if (current && !untyped) run.toggleRange(); else run.togglePlay(); return true;
          case "ArrowLeft": run.step(event.shiftKey ? -10 : -1); return true;
          case "ArrowRight": run.step(event.shiftKey ? 10 : 1); return true;
          case ",": run.step(-FRAME_SECONDS); return true;
          case ".": run.step(FRAME_SECONDS); return true;
          case "Escape": if (current) { run.finishEdit(); return true; } return false;
          case "i": case "I": if (current && cuesEditable) {
            update(current.id, { start_seconds: Math.min(time, filterEnd(current, duration) - FRAME_SECONDS) }); return true;
          } return false;
          case "o": case "O": if (current && cuesEditable) {
            update(current.id, { end_seconds: Math.max(time, current.start_seconds + FRAME_SECONDS) }); return true;
          } return false;
          case "n": case "N": if (!current && cuesEditable) { run.addFilter(); return true; } return false;
          case "e": case "E": { const id = now[0]?.id ?? chosen; if (!current && id) { run.startEdit(id); return true; } return false; }
          default: return false;
        }
      })();
      if (handled) event.preventDefault();
    };
    globalThis.addEventListener("keydown", onKey);
    return () => globalThis.removeEventListener("keydown", onKey);
  }, [update, duration]);

  return {
    filters, padding, duration, clock, active, activeIds, enforce, setEnforce, editing, editingFilter, editingUntyped, editError,
    selectedId, window, setWindow, range, rangePlaying, rangeOptions, setRangeOptions, deleted,
    seek, togglePlay, update, chooseType, startEdit, addFilter, finishEdit, remove, undoDelete, toggleRange, selectFilter, step,
  };
}
