import { memo, useEffect, useMemo, useRef, useState } from "react";

import type { McfRegistry } from "../../api/api-mcf-types";
import type { ReviewFilter } from "../../api/api-review-types";
import { CensoredAudioWord } from "../review-results";
import { classificationLabel, familyColor, formatTimecode, playbackRange } from "./interactive-model";

export interface FilterListProps {
  filters: ReviewFilter[];
  registry: McfRegistry | null;
  padding: number;
  duration: number;
  time: number;
  playing: boolean;
  activeIds: ReadonlySet<string>;
  selectedId: string | null;
  requiredIds: ReadonlySet<string>;
  filtersEditable: boolean;
  cuesEditable: boolean;
  onSelect: (id: string) => void;
  onEdit: (id: string) => void;
  onDelete: (id: string) => void;
  onToggle: (id: string, enabled: boolean) => void;
}

type Show = "all" | "enabled" | "disabled" | "unclassified";
const SOON_SECONDS = 5;

/** Every filter in time order, highlighting the ones at the playhead and following playback. */
export function InteractiveFilterList(props: FilterListProps) {
  const { filters, registry, padding, duration, time, playing, activeIds } = props;
  const [query, setQuery] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [follow, setFollow] = useState(true);
  const list = useRef<HTMLDivElement>(null);
  const hovered = useRef(false);
  const rows = useMemo(() => {
    const text = query.trim().toLowerCase();
    return filters
      .map((filter) => ({ filter, label: classificationLabel(registry, filter), range: playbackRange(filter, padding, duration) }))
      .filter(({ filter, label }) => (show === "all" || (show === "enabled" && filter.selected) || (show === "disabled" && !filter.selected)
        || (show === "unclassified" && !filter.category))
        && (!text || `${label} ${filter.label ?? ""} ${filter.details ?? ""} ${filter.mcf_comment ?? ""}`.toLowerCase().includes(text)))
      .sort((a, b) => a.range.start - b.range.start || a.range.end - b.range.end);
  }, [filters, registry, padding, duration, query, show]);
  const activeKey = [...activeIds].join();

  useEffect(() => {
    if (!follow || !activeKey || hovered.current) return;
    list.current?.querySelector(".ifl-row.active")?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeKey, follow]);

  const enabled = filters.filter((filter) => filter.selected).length;
  return <section className="ifl" aria-label="Filters">
    <div className="ifl-head">
      <input type="search" placeholder="Search filters" aria-label="Search filters" value={query} onChange={(event) => setQuery(event.target.value)} />
      <select aria-label="Show filters" value={show} onChange={(event) => setShow(event.target.value as Show)}>
        <option value="all">All</option><option value="enabled">Enabled</option><option value="disabled">Disabled</option>
        <option value="unclassified">Needs classification</option>
      </select>
      <label className="ifl-follow" title="Scroll to the filters at the playhead"><input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} /> Follow</label>
    </div>
    <div className="ifl-rows" ref={list} onPointerEnter={() => { hovered.current = true; }} onPointerLeave={() => { hovered.current = false; }}>
      {rows.map(({ filter, label, range }) => {
        const until = range.start - time;
        return <FilterRow key={filter.id} filter={filter} label={label} start={range.start} end={range.end}
          active={activeIds.has(filter.id)} selected={props.selectedId === filter.id}
          soon={playing && until > 0 && until <= SOON_SECONDS ? Math.ceil(until) : null}
          required={props.requiredIds.has(filter.id)} filtersEditable={props.filtersEditable} cuesEditable={props.cuesEditable}
          onSelect={props.onSelect} onEdit={props.onEdit} onDelete={props.onDelete} onToggle={props.onToggle} />;
      })}
      {!rows.length && <p className="ifl-empty">No filters match.</p>}
    </div>
    <p className="ifl-foot">{filters.length} filters · {enabled} enabled</p>
  </section>;
}

type RowProps = Pick<FilterListProps, "filtersEditable" | "cuesEditable" | "onSelect" | "onEdit" | "onDelete" | "onToggle"> & {
  filter: ReviewFilter; label: string; start: number; end: number; active: boolean; selected: boolean; soon: number | null; required: boolean;
};

const FilterRow = memo(function FilterRow({ filter, label, start, end, active, selected, soon, required, filtersEditable, cuesEditable, onSelect, onEdit, onDelete, onToggle }: RowProps) {
  const className = ["ifl-row", active ? "active" : "", selected ? "selected" : "", soon !== null ? "soon" : "", filter.selected ? "" : "disabled"].join(" ");
  const text = filter.label || filter.details || filter.mcf_comment;
  return <article className={className} style={{ "--family": familyColor(filter.category) } as React.CSSProperties}
    onClick={(event) => { if (!(event.target as HTMLElement).closest("button, label")) onSelect(filter.id); }}
    onDoubleClick={(event) => { if (!(event.target as HTMLElement).closest("button, label")) onEdit(filter.id); }}>
    <div className="ifl-main">
      <div className="ifl-time">{formatTimecode(start, true)} – {formatTimecode(end, true)}
        {active && <span className="ifl-now">Now</span>}{soon !== null && <span className="ifl-soon">in {soon}s</span>}</div>
      <div className="ifl-title">{label}{filter.severity && <span className={`ifl-severity ${filter.severity}`}>{filter.severity}</span>}</div>
      <div className="ifl-meta"><span className={`ifl-action ${filter.edit_action}`}>{filter.edit_action === "mute" ? "Mute" : "Skip"}</span>
        {text && <span className="ifl-text">{filter.source === "audio" ? <CensoredAudioWord word={text} context={filter.details} /> : text}</span>}{required && <span>Required by policy</span>}</div>
    </div>
    <div className="ifl-actions">
      <label className="ifl-switch" title={filter.selected ? "Enabled: enforced in filtered playback" : "Disabled: not enforced"}>
        <input type="checkbox" aria-label={`Enable ${label} at ${formatTimecode(start)}`} checked={filter.selected}
          disabled={!filtersEditable || required} onChange={(event) => onToggle(filter.id, event.target.checked)} /><span />
      </label>
      <button type="button" className="icon-button" aria-label={`Edit ${label} at ${formatTimecode(start)}`} title="Edit (E)" onClick={() => onEdit(filter.id)}>✎</button>
      <button type="button" className="icon-button ifl-delete" aria-label={`Delete ${label} at ${formatTimecode(start)}`} title="Delete"
        disabled={!cuesEditable || required} onClick={() => onDelete(filter.id)}>🗑</button>
    </div>
  </article>;
});
