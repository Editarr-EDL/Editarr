import type { VerificationCue } from "../api/api-stable-media";
import { filterName } from "./community-master-format";

/** Whether any cue has dialogue worth comparing, so the column can be omitted for video-only scans. */
export function cuesHaveDialogue(cues: VerificationCue[]) {
  return cues.some((cue) => cue.original_text || cue.label || cue.target_dialogue);
}

export function cueFilterName(cue: VerificationCue) {
  const channel = cue.channel === "audio" ? "Audio" : cue.channel === "video" ? "Video" : "Both";
  return cue.category ? `${channel} · ${filterName({ category: cue.category, subcategory: cue.subcategory })}` : channel;
}

function OriginalText({ text, label }: { text: string; label: string | null | undefined }) {
  const at = label ? text.toLocaleLowerCase().indexOf(label.toLocaleLowerCase()) : -1;
  if (!label || at < 0) return <>{text}</>;
  return <>{text.slice(0, at)}<mark>{text.slice(at, at + label.length)}</mark>{text.slice(at + label.length)}</>;
}

/** Compare what the original scan heard with this version's transcript at the proposed time. */
export function VerificationCueDialogue({ cue, showTarget }: { cue: VerificationCue; showTarget: boolean }) {
  const original = cue.original_text || cue.label;
  const target = cue.target_dialogue;
  return <dl className="verification-dialogue">
    <div><dt>Original</dt><dd>{original
      ? <OriginalText text={original} label={cue.label} />
      : <span className="muted-copy">No saved text</span>}</dd></div>
    {showTarget && <div><dt>This version</dt><dd>{cue.target_start === null
      ? <span className="muted-copy">Not aligned</span>
      : target
        ? <>{target.before && `${target.before} `}{target.matched
          ? <mark>{target.matched}</mark>
          : <span className="muted-copy">(no words in cue)</span>}{target.after && ` ${target.after}`}</>
        : <span className="muted-copy">No dialogue near this time</span>}</dd></div>}
  </dl>;
}
