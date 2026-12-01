import { useEffect, useState } from "react";

import type { McfRegistry } from "../../api/api-mcf-types";
import type { ReviewFilter } from "../../api/api-review-types";
import { McfClassificationFields, McfRegistryStatus } from "../review-mcf";
import { FRAME_SECONDS, classificationLabel, formatTimecode, parseTimecode, snapToFrame } from "./interactive-model";

export interface RangeOptions { lead: boolean; apply: boolean; loop: boolean }

export interface FilterEditorProps {
  filter: ReviewFilter;
  isNew: boolean;
  registry: McfRegistry | null;
  registryError: string | null;
  time: number;
  duration: number;
  rangePlaying: boolean;
  rangeOptions: RangeOptions;
  severityLocked: boolean;
  required: boolean;
  metadataEditable: boolean;
  cuesEditable: boolean;
  filtersEditable: boolean;
  onRangeOptionsChange: (options: RangeOptions) => void;
  onToggleRange: () => void;
  onChange: (patch: Partial<ReviewFilter>) => void;
  onSeek: (time: number) => void;
  onDelete: () => void;
  onDone: () => void;
}

const NUDGES = [[-1, "−1s"], [-FRAME_SECONDS, "−1f"], [FRAME_SECONDS, "+1f"], [1, "+1s"]] as const;

function TimeField({ label, value, disabled, onCommit, onMark, onNudge }: {
  label: "Start" | "End"; value: number; disabled: boolean;
  onCommit: (seconds: number) => void; onMark: () => void; onNudge: (delta: number) => void;
}) {
  const [text, setText] = useState(formatTimecode(value, true));
  const [focused, setFocused] = useState(false);
  useEffect(() => { if (!focused) setText(formatTimecode(value, true)); }, [value, focused]);
  const parsed = parseTimecode(text);
  const commit = () => { if (parsed !== null) onCommit(parsed); else setText(formatTimecode(value, true)); };
  return <div className="ife-time">
    <span className="ife-label">{label}</span>
    <div className="ife-nudge">
      {NUDGES.slice(0, 2).map(([delta, name]) => <button key={name} type="button" disabled={disabled} aria-label={`${label} ${name}`} onClick={() => onNudge(delta)}>{name}</button>)}
      <input aria-label={`${label} time`} value={text} disabled={disabled} aria-invalid={parsed === null}
        onFocus={() => setFocused(true)} onBlur={() => { setFocused(false); commit(); }}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Enter") { commit(); (event.target as HTMLInputElement).blur(); } }} />
      {NUDGES.slice(2).map(([delta, name]) => <button key={name} type="button" disabled={disabled} aria-label={`${label} ${name}`} onClick={() => onNudge(delta)}>{name}</button>)}
    </div>
    <button type="button" className="btn-secondary compact-button" disabled={disabled} onClick={onMark}>
      Set {label.toLowerCase()} to playhead
    </button>
  </div>;
}

/** Edit one filter while playback is paused: fine timing, range testing, and classification. */
export function InteractiveFilterEditor(props: FilterEditorProps) {
  const { filter, duration, onChange, onSeek } = props;
  const end = filter.end_seconds ?? duration;
  const setStart = (seconds: number) => {
    const start = Math.min(Math.max(0, snapToFrame(seconds)), end - FRAME_SECONDS);
    onChange({ start_seconds: start });
    onSeek(start);
  };
  const setEnd = (seconds: number) => {
    const next = Math.max(Math.min(snapToFrame(seconds), duration || Infinity), filter.start_seconds + FRAME_SECONDS);
    onChange({ end_seconds: next });
    onSeek(next);
  };
  const options = props.rangeOptions;
  const description = filter.mcf_comment ?? filter.details ?? "";
  return <section className="ife" aria-label={props.isNew ? "New filter" : "Edit filter"}>
    <header className="ife-head">
      <div><span className="ife-kicker">{props.isNew ? "New filter" : "Edit filter"}</span><h3>{classificationLabel(props.registry, filter)}</h3></div>
    </header>
    <fieldset className="ife-section" disabled={!props.cuesEditable}>
      <legend className="sr-only">Timing</legend>
      <TimeField label="Start" value={filter.start_seconds} disabled={!props.cuesEditable}
        onCommit={setStart} onMark={() => setStart(props.time)} onNudge={(delta) => setStart(filter.start_seconds + delta)} />
      <TimeField label="End" value={end} disabled={!props.cuesEditable}
        onCommit={setEnd} onMark={() => setEnd(props.time)} onNudge={(delta) => setEnd(end + delta)} />
    </fieldset>
    <div className="ife-range">
      <button type="button" className="btn-primary" onClick={props.onToggleRange}>{props.rangePlaying ? "■ Stop" : "▶ Play filter range"}</button>
      <label><input type="checkbox" checked={options.lead} onChange={(event) => props.onRangeOptionsChange({ ...options, lead: event.target.checked })} /> 2 s before and after</label>
      <label><input type="checkbox" checked={options.apply} onChange={(event) => props.onRangeOptionsChange({ ...options, apply: event.target.checked })} /> Apply filter</label>
      <label><input type="checkbox" checked={options.loop} onChange={(event) => props.onRangeOptionsChange({ ...options, loop: event.target.checked })} /> Loop</label>
      <span className="ife-length">Length {(end - filter.start_seconds).toFixed(2)} s</span>
    </div>
    <fieldset className="ife-section ife-fields" disabled={!props.metadataEditable}>
      <legend className="sr-only">Classification</legend>
      {props.registry
        ? <McfClassificationFields controlId={`Filter ${filter.id}`} registry={props.registry} value={filter} onChange={onChange} severityLocked={props.severityLocked} />
        : <McfRegistryStatus error={props.registryError} />}
      <div className="field"><span>Action</span><div className="ife-segment" role="radiogroup" aria-label="Action">
        {(["mute", "skip"] as const).map((action) => <button key={action} type="button" role="radio" aria-checked={filter.edit_action === action}
          disabled={!props.cuesEditable} className={filter.edit_action === action ? "on" : ""}
          onClick={() => onChange({ edit_action: action })}>{action === "mute" ? "Mute audio" : "Skip video"}</button>)}
      </div></div>
      <label className="field"><span>Details</span><input aria-label="Details" value={filter.label ?? ""}
        placeholder="Short label, such as the word or scene" onChange={(event) => onChange({ label: event.target.value || null })} /></label>
      <label className="field"><span>Description</span><textarea aria-label="Description" rows={2} value={description}
        placeholder="What happens here" onChange={(event) => onChange({ details: event.target.value || null, mcf_comment: null })} /></label>
    </fieldset>
    <label className="ife-enabled"><input type="checkbox" checked={filter.selected} disabled={!props.filtersEditable || props.required}
      onChange={(event) => onChange({ selected: event.target.checked })} /> Enabled — enforce during filtered playback</label>
    <footer className="ife-foot">
      <button type="button" className="danger-button compact-button" onClick={props.onDelete} disabled={!props.cuesEditable || props.required}>Delete filter</button>
      <span className="ife-keys">Space plays the range · , . step a frame · I / O set start / end · Esc done</span>
      <button type="button" className="btn-primary" onClick={props.onDone}>Done · resume playback</button>
    </footer>
  </section>;
}
