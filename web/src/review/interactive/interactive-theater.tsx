import type { McfRegistry } from "../../api/api-mcf-types";
import type { ReviewFilter } from "../../api/api-review-types";
import { CensoredAudioWord } from "../review-results";
import { classificationLabel, familyColor, filterEnd, formatTimecode, playbackRange } from "./interactive-model";

export interface TheaterOverlayProps {
  filters: ReviewFilter[];
  active: ReviewFilter[];
  registry: McfRegistry | null;
  padding: number;
  duration: number;
  time: number;
  requiredIds: ReadonlySet<string>;
  filtersEditable: boolean;
  cuesEditable: boolean;
  onEdit: (id: string) => void;
  onDelete: (id: string) => void;
  onToggle: (id: string, enabled: boolean) => void;
  onSeek: (time: number) => void;
}

const UP_NEXT_COUNTDOWN_SECONDS = 10;

/** Cards for the filters at the playhead and a countdown to the next one, shown over the video. */
export function TheaterOverlay(props: TheaterOverlayProps) {
  const { registry, time } = props;
  const next = props.filters
    .filter((filter) => filter.selected)
    .map((filter) => ({ filter, start: playbackRange(filter, props.padding, props.duration).start }))
    .filter(({ start }) => start > time)
    .sort((a, b) => a.start - b.start)[0];
  return <>
    <div className="ith-now">
      {props.active.map((filter) => {
        const label = classificationLabel(registry, filter);
        const required = props.requiredIds.has(filter.id);
        return <div key={filter.id} className={`ith-card${filter.selected ? "" : " disabled"}`} style={{ "--family": familyColor(filter.category) } as React.CSSProperties}>
          <div className="ith-card-text"><b>{label}</b>{filter.severity && <span className={`ifl-severity ${filter.severity}`}>{filter.severity}</span>}
            <small>{filter.edit_action === "mute" ? "Mute" : "Skip"} · {formatTimecode(filter.start_seconds, true)} – {formatTimecode(filterEnd(filter, props.duration), true)}{filter.label && <> · {filter.source === "audio" ? <CensoredAudioWord word={filter.label} context={filter.details} /> : filter.label}</>}</small></div>
          <label className="ifl-switch" title="Enabled"><input type="checkbox" aria-label={`Enable ${label}`} checked={filter.selected}
            disabled={!props.filtersEditable || required} onChange={(event) => props.onToggle(filter.id, event.target.checked)} /><span /></label>
          <button type="button" className="icon-button" aria-label={`Edit ${label}`} onClick={() => props.onEdit(filter.id)}>✎</button>
          <button type="button" className="icon-button ifl-delete" aria-label={`Delete ${label}`} disabled={!props.cuesEditable || required}
            onClick={() => props.onDelete(filter.id)}>🗑</button>
        </div>;
      })}
    </div>
    {next && <button type="button" className="ith-next" onClick={() => props.onSeek(Math.max(0, next.start - 2))}>
      Up next: {classificationLabel(registry, next.filter)} {next.start - time <= UP_NEXT_COUNTDOWN_SECONDS
        ? <b>in {Math.ceil(next.start - time)} s</b> : <>at {formatTimecode(next.start)}</>}
    </button>}
  </>;
}
