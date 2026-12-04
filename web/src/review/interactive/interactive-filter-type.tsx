import type { KeyboardEvent } from "react";
import { useId, useRef } from "react";

import type { ReviewFilter } from "../../api/api-review-types";
import type { FilterType } from "./interactive-model";

const TYPES = [
  { value: "audio", label: "Audio", icon: "🔊", blurb: "An audible word or sound", enforce: "Enforced by muting" },
  { value: "visual", label: "Video", icon: "🎬", blurb: "Something seen on screen", enforce: "Enforced by skipping" },
] as const;

const STEPS: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

export const filterTypeOf = (filter: Pick<ReviewFilter, "source">): FilterType => filter.source === "audio" ? "audio" : "visual";

/** Why a filter's type cannot change, or null when it is a manual filter whose type can.
 * @param manual Added by hand rather than detected by a scan or shared by the community.
 * @param required Required by the owner's filter policy, which pins its evidence.
 */
export function fixedTypeNote(filter: Pick<ReviewFilter, "source" | "community_source_id">, manual: boolean, required: boolean): string | null {
  const type = filterTypeOf(filter) === "audio" ? "audio" : "video";
  if (filter.community_source_id) return `Community ${type} filter — type is fixed`;
  if (!manual) return `Detected from ${type} — type is fixed`;
  return required ? "Required by your filter policy — type is fixed" : null;
}

export interface FilterTypeChoiceProps {
  value: FilterType | null;
  editable: boolean;
  note: string | null;
  onChange: (type: FilterType) => void;
}

/** Audio or video radio cards. Large until a type is chosen, then a compact switcher. */
export function FilterTypeChoice({ value, editable, note, onChange }: FilterTypeChoiceProps) {
  const id = useId();
  const cards = useRef<(HTMLButtonElement | null)[]>([]);
  const focusable = Math.max(0, TYPES.findIndex((type) => type.value === value));
  const choose = (type: FilterType) => { if (type !== value) onChange(type); };
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = STEPS[event.key];
    if (step) {
      const next = (index + step + TYPES.length) % TYPES.length;
      choose(TYPES[next].value);
      cards.current[next]?.focus();
    } else if (event.key === " " || event.key === "Enter") choose(TYPES[index].value);
    else return;
    // Keep the review's playback shortcuts from also handling the key.
    event.preventDefault();
  };
  const hint = value ? (editable ? "You can change this any time" : "") : "Required";
  return <div className={`ife-type ${value ? "chosen" : "pending"}`} role="radiogroup" aria-required="true"
    aria-labelledby={`${id}-q`} aria-describedby={note ? `${id}-note` : undefined}>
    <div className="ife-type-q" id={`${id}-q`}>{value ? "Filter type" : "What does this filter cover?"}
      <small id={`${id}-note`}>{note ?? hint}</small></div>
    {TYPES.map((type, index) => <button key={type.value} ref={(element) => { cards.current[index] = element; }}
      type="button" role="radio" aria-checked={value === type.value} tabIndex={index === focusable ? 0 : -1}
      disabled={!editable} className={`ife-type-card ${type.value}`} aria-describedby={`${id}-${type.value}`}
      onClick={() => choose(type.value)} onKeyDown={(event) => onKeyDown(event, index)}>
      <span className="ic" aria-hidden="true">{type.icon}</span><b>{type.label}</b>
      <span className="blurb" id={`${id}-${type.value}`}>{type.blurb}</span><span className="enf">{type.enforce}</span>
    </button>)}
  </div>;
}
