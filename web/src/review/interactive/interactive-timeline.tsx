import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

import type { McfRegistry } from "../../api/api-mcf-types";
import type { ReviewFilter } from "../../api/api-review-types";
import type { TimeWindow } from "./interactive-model";
import { classificationLabel, clampWindow, familyColor, formatTimecode, playbackRange, snapToFrame, timelineTicks, zoomWindow } from "./interactive-model";

export interface TimelineProps {
  filters: ReviewFilter[];
  registry: McfRegistry | null;
  padding: number;
  duration: number;
  time: number;
  playing: boolean;
  window: TimeWindow;
  onWindowChange: (window: TimeWindow) => void;
  follow: boolean;
  activeIds: ReadonlySet<string>;
  selectedId: string | null;
  editingId: string | null;
  range: { start: number; end: number } | null;
  cuesEditable: boolean;
  /** One thin lane without labels, for the theater scrubber. */
  compact?: boolean;
  onSeek: (time: number) => void;
  onSelect: (id: string) => void;
  onEdit: (id: string) => void;
  onRetime: (id: string, start: number, end: number) => void;
}

type Drag = { kind: "seek" } | { kind: "start" | "end"; id: string } | { kind: "move"; id: string; offset: number; length: number };

const LABEL_WIDTH = 120;

function lanesFor(filters: ReviewFilter[], registry: McfRegistry | null, compact: boolean) {
  if (compact) return [{ key: "*", label: "" }];
  const present = new Set(filters.map((filter) => filter.category ?? ""));
  const families = (registry?.families ?? []).filter((family) => present.has(family.token))
    .map((family) => ({ key: family.token as string, label: family.label }));
  const known = new Set(families.map((family) => family.key));
  for (const token of present) if (token && !known.has(token)) families.push({ key: token, label: token });
  return present.has("") ? [...families, { key: "", label: "Unclassified" }] : families;
}

/** Zoomable timeline with one lane per filter family and direct trimming of the edited filter. */
export function InteractiveTimeline(props: TimelineProps) {
  const { window: view, duration, time, playing, follow, onWindowChange, compact = false } = props;
  const host = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const drag = useRef<Drag | null>(null);
  const [hover, setHover] = useState<{ x: number; time: number } | null>(null);
  const labelWidth = compact ? 0 : LABEL_WIDTH;
  const trackWidth = Math.max(1, width - labelWidth);
  const span = view.end - view.start;
  const toX = (seconds: number) => labelWidth + ((seconds - view.start) / span) * trackWidth;
  const toTime = (clientX: number) => {
    const rect = host.current?.getBoundingClientRect();
    return rect ? view.start + ((clientX - rect.left - labelWidth) / trackWidth) * span : view.start;
  };

  useLayoutEffect(() => {
    const element = host.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(element);
    setWidth(element.clientWidth);
    return () => observer.disconnect();
  }, []);

  const latest = useRef({ view, duration, onWindowChange, toTime });
  latest.current = { view, duration, onWindowChange, toTime };
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const { view: current, duration: total, onWindowChange: change, toTime: at } = latest.current;
      if (Math.abs(event.deltaX) > Math.abs(event.deltaY) && !event.ctrlKey) {
        const shift = (event.deltaX / Math.max(1, element.clientWidth)) * (current.end - current.start);
        change(clampWindow(current.start + shift, current.end + shift, total));
      } else {
        change(zoomWindow(current, event.deltaY > 0 ? 1.25 : 0.8, at(event.clientX), total));
      }
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);

  useEffect(() => {
    if (!follow || !playing || drag.current) return;
    if (time > view.start + span * 0.9 || time < view.start) onWindowChange(clampWindow(time - span * 0.1, time + span * 0.9, duration));
  }, [follow, playing, time, view.start, span, duration, onWindowChange]);

  const apply = (event: ReactPointerEvent) => {
    const current = drag.current;
    if (!current) return;
    const at = Math.min(Math.max(0, toTime(event.clientX)), duration);
    const filter = "id" in current ? props.filters.find((item) => item.id === current.id) : null;
    if (current.kind === "seek") props.onSeek(at);
    else if (filter && current.kind === "start") props.onRetime(filter.id, Math.min(snapToFrame(at), (filter.end_seconds ?? duration) - 1 / 24), filter.end_seconds ?? duration);
    else if (filter && current.kind === "end") props.onRetime(filter.id, filter.start_seconds, Math.max(snapToFrame(at), filter.start_seconds + 1 / 24));
    else if (filter && current.kind === "move") {
      const start = Math.min(Math.max(0, snapToFrame(at - current.offset)), duration - current.length);
      props.onRetime(filter.id, start, start + current.length);
    }
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    const handle = target.closest<HTMLElement>("[data-handle]");
    const clip = target.closest<HTMLElement>("[data-filter-id]");
    const id = clip?.dataset.filterId ?? null;
    if (props.editingId && props.cuesEditable && handle && id === props.editingId) {
      drag.current = { kind: handle.dataset.handle as "start" | "end", id };
    } else if (props.editingId && props.cuesEditable && id === props.editingId) {
      const filter = props.filters.find((item) => item.id === id)!;
      const end = filter.end_seconds ?? duration;
      drag.current = { kind: "move", id, offset: toTime(event.clientX) - filter.start_seconds, length: end - filter.start_seconds };
    } else if (id && !props.editingId) {
      props.onSelect(id);
      return;
    } else drag.current = { kind: "seek" };
    event.currentTarget.setPointerCapture(event.pointerId);
    apply(event);
    event.preventDefault();
  };

  const ticks = timelineTicks(view, trackWidth);
  const playheadX = toX(time);
  return <div className={`itl${compact ? " itl-compact" : ""}`} ref={host}
    onPointerDown={onPointerDown}
    onPointerMove={(event) => {
      apply(event);
      const at = toTime(event.clientX);
      const rect = host.current!.getBoundingClientRect();
      setHover(event.clientX - rect.left > labelWidth ? { x: event.clientX - rect.left, time: at } : null);
    }}
    onPointerUp={() => { drag.current = null; }}
    onPointerCancel={() => { drag.current = null; }}
    onPointerLeave={() => setHover(null)}
    onDoubleClick={(event) => {
      const id = (event.target as HTMLElement).closest<HTMLElement>("[data-filter-id]")?.dataset.filterId;
      if (id && !props.editingId) props.onEdit(id);
    }}
    role="group" aria-label="Filter timeline">
    <div className="itl-ticks" aria-hidden="true">
      {ticks.ticks.map((tick) => <span key={tick} style={{ left: toX(tick) }}>{ticks.step < 1 ? formatTimecode(tick, true).slice(-8) : formatTimecode(tick)}</span>)}
    </div>
    <TimelineLanes filters={props.filters} registry={props.registry} padding={props.padding} duration={duration} view={view}
      activeIds={props.activeIds} selectedId={props.selectedId} editingId={props.editingId} cuesEditable={props.cuesEditable}
      compact={compact} labelWidth={labelWidth} trackWidth={trackWidth} />
    {props.range && <div className="itl-range" style={{ left: toX(props.range.start), width: toX(props.range.end) - toX(props.range.start) }} />}
    {playheadX >= labelWidth && playheadX <= labelWidth + trackWidth && <div className="itl-playhead" style={{ left: playheadX }} />}
    {hover && <div className="itl-hover" style={{ left: hover.x }}>{formatTimecode(hover.time, span < 120)}</div>}
  </div>;
}

type LaneProps = Pick<TimelineProps, "filters" | "registry" | "padding" | "duration" | "activeIds" | "selectedId" | "editingId" | "cuesEditable">
  & { view: TimeWindow; compact: boolean; labelWidth: number; trackWidth: number };

const TimelineLanes = memo(function TimelineLanes(props: LaneProps) {
  const { filters, registry, padding, duration, view, activeIds, selectedId, editingId, cuesEditable, compact, labelWidth, trackWidth } = props;
  const toX = (seconds: number) => labelWidth + ((seconds - view.start) / (view.end - view.start)) * trackWidth;
  const lanes = useMemo(() => lanesFor(filters, registry, compact), [filters, registry, compact]);
  return <div className="itl-lanes">
    {lanes.map((lane) => <div key={lane.key} className="itl-lane">
      {!compact && <span className="itl-lane-label" style={{ "--family": familyColor(lane.key || null) } as React.CSSProperties}>{lane.label}</span>}
      {filters.filter((filter) => compact || (filter.category ?? "") === lane.key).map((filter) => {
        const range = playbackRange(filter, padding, duration);
        if (range.end < view.start || range.start > view.end) return null;
        const left = Math.max(labelWidth, toX(range.start));
        const right = Math.min(labelWidth + trackWidth, toX(range.end));
        const editing = filter.id === editingId;
        const className = ["itl-clip", filter.edit_action, filter.selected ? "" : "disabled", activeIds.has(filter.id) ? "active" : "",
          selectedId === filter.id ? "selected" : "", editing ? "editing" : "", editingId && !editing ? "dimmed" : ""].join(" ");
        const label = classificationLabel(registry, filter);
        return <div key={filter.id} data-filter-id={filter.id} className={className}
          style={{ left, width: Math.max(3, right - left), "--family": familyColor(filter.category) } as React.CSSProperties}
          title={`${label} · ${formatTimecode(range.start, true)}–${formatTimecode(range.end, true)}`}>
          {!compact && right - left > 64 && <span>{label.split(" › ")[1] ?? label}</span>}
          {editing && cuesEditable && <><b data-handle="start" className="itl-handle start" aria-hidden="true" /><b data-handle="end" className="itl-handle end" aria-hidden="true" /></>}
        </div>;
      })}
    </div>)}
  </div>;
});
