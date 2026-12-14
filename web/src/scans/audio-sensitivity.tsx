import type { CSSProperties } from "react";
import type { AudioBlasphemyEstimate, AudioScanTimeEstimates, AudioSensitivity as AudioSensitivityInfo, AudioSensitivityRule } from "../api/api-system-types";
import type { ModelOption } from "./model-catalog";
import { FILM_HOURS, filmScanTime, formatDuration, formatFilmTime, formatMemory, percent } from "./model-estimate";
import { statusView } from "./model-status";

/** "any one flags" or "N of M must agree" for a rule's vote. */
export function voteText(rule: AudioSensitivityRule): string {
  return rule.min_votes <= 1 ? "any one flags" : `${rule.min_votes} of ${rule.members.length} must agree`;
}

/** The slider's spoken value, e.g. "Balanced, catches about 90%". */
export const ruleValueText = (rule: AudioSensitivityRule) => `${rule.name}, catches about ${percent(rule.estimate.recall)}`;

/**
 * Simple-mode sensitivity: a native range over `rules` (precision → recall) with labelled notches, the
 * selected rule's estimated catches, precision, false flags and cost, and the models it runs.
 * Unavailable rules (not in `available`) are skipped by the slider and disabled as notches.
 * @param options The rules' picker options, for download status and unavailable reasons.
 * @param memberName Display name for a member filter id.
 * @param timing Inputs for the whole-scan time line; without them only detection time is shown.
 * @param blasphemy Blasphemy estimates for rules that detect it; the Qwen figures apply when Qwen runs.
 */
export function AudioSensitivity({ rules, available, options, value, defaultId, onChange, memberName, timing, blasphemy, disabled = false }: {
  rules: AudioSensitivityRule[];
  available: Set<string>;
  options: ModelOption[];
  value: string;
  defaultId: string;
  onChange: (ruleId: string) => void;
  memberName: (filterId: string) => string;
  timing?: { times: AudioScanTimeEstimates; transcriberId: string; transcriberName: string; qwenAvailable: boolean };
  blasphemy?: AudioSensitivityInfo["blasphemy"];
  disabled?: boolean;
}) {
  const index = Math.max(0, rules.findIndex((rule) => rule.id === value));
  const rule = rules[index];
  if (!rule) return null;
  const option = options.find((candidate) => candidate.id === rule.id);
  const status = option ? statusView(option.status) : null;
  const estimate = rule.estimate;
  const qwen = timing?.qwenAvailable ?? false;
  const blasphemyEstimate = rule.blasphemy && blasphemy ? (qwen ? blasphemy.rules_and_qwen : blasphemy.rules) : undefined;
  // The sentence filters stay loaded while the blasphemy check runs, so its memory adds to the peak.
  const peakMemory = estimate.memory_mb + (blasphemyEstimate?.memory_mb ?? 0);
  const memoryNote = !timing ? `${formatFilmTime(estimate.seconds_per_audio_hour)} per film`
    : qwen && !blasphemyEstimate ? "sentence filters, without Qwen" : "peak while scanning";

  /** Move to `target`, skipping unavailable rules in the direction of travel. */
  const select = (target: number) => {
    const step = target >= index ? 1 : -1;
    for (let next = target; next >= 0 && next < rules.length; next += step) {
      if (available.has(rules[next].id)) { if (next !== index) onChange(rules[next].id); return; }
    }
  };
  const unavailableReason = (candidate: AudioSensitivityRule) => {
    const candidateStatus = options.find((item) => item.id === candidate.id)?.status;
    return candidateStatus?.kind === "unavailable" ? candidateStatus.reason : "A model this level needs isn’t available on this server";
  };

  return <div className="audio-sensitivity" style={{ "--notches": rules.length } as CSSProperties}>
    <div className="audio-sensitivity-head">
      <span className="audio-sensitivity-label">Sensitivity</span>
      <span className="audio-sensitivity-current"><strong>{rule.name}</strong>{rule.id === defaultId && <span> · default</span>}</span>
    </div>
    <div className="audio-sensitivity-ends" aria-hidden="true">
      <span><b>Precision</b><span className="audio-sensitivity-hint"> · fewer false flags</span></span>
      <span><span className="audio-sensitivity-hint">catch more · </span><b>Recall</b></span>
    </div>
    <div className="audio-sensitivity-slider">
      <span className="audio-sensitivity-rail" aria-hidden="true">
        {rules.map((item) => <span key={item.id} className="audio-sensitivity-dot"
          data-unavailable={available.has(item.id) ? undefined : true} />)}
      </span>
      <input type="range" min={0} max={rules.length - 1} step={1} value={index} aria-label="Sensitivity"
        aria-valuetext={ruleValueText(rule)} disabled={disabled} onChange={(event) => select(Number(event.target.value))} />
    </div>
    <div className="audio-sensitivity-notches">
      {rules.map((item, position) => {
        const off = !available.has(item.id);
        return <button key={item.id} type="button" tabIndex={-1} className="audio-sensitivity-notch"
          aria-pressed={position === index} aria-disabled={off || disabled || undefined}
          title={off ? unavailableReason(item) : undefined} onClick={() => { if (!off && !disabled) select(position); }}>
          <span className="audio-sensitivity-notch-name">{item.name}</span>
          {" "}
          <span className="audio-sensitivity-notch-recall">{percent(item.estimate.recall)}</span>
        </button>;
      })}
    </div>
    <dl className="audio-sensitivity-stats">
      <div><dt>Catches</dt><dd>~{percent(estimate.recall)}</dd><small>of sexual &amp; profane lines</small></div>
      <div><dt>Flags correct</dt><dd>~{percent(estimate.precision)}</dd><small>precision</small></div>
      <div><dt>False flags</dt><dd>~{Math.round(estimate.false_flags_per_hour * FILM_HOURS)}</dd><small>per 2-hour film</small></div>
      <div><dt>Memory</dt><dd>{formatMemory(timing ? peakMemory : estimate.memory_mb)}</dd><small>{memoryNote}</small></div>
    </dl>
    {blasphemyEstimate && <p className="audio-sensitivity-blasphemy">
      <strong>Blasphemy</strong>: catches ~{percent(blasphemyEstimate.recall)} · ~{Math.round(blasphemyEstimate.false_flags_per_hour * FILM_HOURS)} false
      flags per 2-hour film · {qwen ? "NO BLASPHEMY rules and a Qwen check" : "NO BLASPHEMY rules"}.
      {" "}<span className="audio-sensitivity-hint">Sincere religious speech isn’t flagged.</span>
    </p>}
    {timing && <ScanTimeLine rule={rule} timing={timing} blasphemy={blasphemyEstimate} />}
    <div className="audio-sensitivity-models">
      <span className="audio-sensitivity-models-label">Runs</span>
      <ul aria-label={`Models in ${rule.name}`}>
        {rule.members.map((member) => <li key={member.filter} className="audio-sensitivity-chip">{memberName(member.filter)}</li>)}
        {blasphemyEstimate && <li className="audio-sensitivity-chip">NO BLASPHEMY rules</li>}
        {blasphemyEstimate && qwen && <li className="audio-sensitivity-chip">Qwen blasphemy check</li>}
      </ul>
      <span className="audio-sensitivity-chip" data-kind="vote">{voteText(rule)}</span>
      {status && <span className="model-picker-badge" data-kind="status" data-tone={status.tone}>{status.chip}</span>}
    </div>
  </div>;
}

/** "About 12 min for a 2-hour film: transcription ~1 min (Apple Speech) · detection ~4 s · …". */
function ScanTimeLine({ rule, timing, blasphemy }: {
  rule: AudioSensitivityRule;
  timing: { times: AudioScanTimeEstimates; transcriberId: string; transcriberName: string; qwenAvailable: boolean };
  blasphemy?: AudioBlasphemyEstimate;
}) {
  const time = filmScanTime(rule.estimate, timing.times, timing.transcriberId, timing.qwenAvailable, blasphemy);
  const parts = [
    time.transcription === null ? `transcription with ${timing.transcriberName} (time not measured)`
      : `transcription ${formatDuration(time.transcription)} (${timing.transcriberName})`,
    `detection ${formatDuration(time.detection)}`,
    time.blasphemy >= 1 ? `Qwen blasphemy check ${formatDuration(time.blasphemy)}` : null,
    time.categorization ? `Qwen rating each finding ${formatDuration(time.categorization)}` : null,
  ].filter(Boolean);
  return <p className="audio-sensitivity-time">
    <strong>About {formatDuration(time.total).replace("~", "")} for a 2-hour film</strong>: {parts.join(" · ")}.
    {" "}<span className="audio-sensitivity-hint">Cached transcripts are reused.</span>
  </p>;
}
