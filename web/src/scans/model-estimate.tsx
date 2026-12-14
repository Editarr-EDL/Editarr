import type { AudioBlasphemyEstimate, AudioFilterEstimate, AudioScanTimeEstimates } from "../api/api-system-types";

/** Film length used to turn hourly estimates into per-film numbers. */
export const FILM_HOURS = 2;

export const percent = (rate: number) => `${Math.round(rate * 100)}%`;

/** Approximate memory, e.g. "~60 MB" or "~2.6 GB". */
export function formatMemory(megabytes: number): string {
  return megabytes < 1000 ? `~${Math.round(megabytes)} MB` : `~${(megabytes / 1000).toFixed(1).replace(/\.0$/, "")} GB`;
}

/** Approximate processing time for a 2-hour film, e.g. "~4 s" or "~70 min". */
export function formatFilmTime(secondsPerAudioHour: number): string {
  const seconds = secondsPerAudioHour * FILM_HOURS;
  if (seconds < 1) return "<1 s";
  return seconds < 90 ? `~${Math.round(seconds)} s` : `~${Math.round(seconds / 60)} min`;
}

/** Approximate duration, e.g. "~4 s", "~12 min" or "~1 h 10 min". */
export function formatDuration(seconds: number): string {
  if (seconds < 1) return "<1 s";
  if (seconds < 90) return `~${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `~${minutes} min` : `~${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
}

/** Estimated seconds for each part of scanning a 2-hour film's audio. */
export interface FilmScanTime {
  /** Null when the transcriber's speed is unknown. */
  transcription: number | null;
  detection: number;
  /** Blasphemy detection; 0 for filters without it. */
  blasphemy: number;
  /** Qwen's categorization of every finding; 0 where Qwen is unavailable. */
  categorization: number;
  total: number;
}

/**
 * Total time to scan a 2-hour film's audio: transcription with `transcriberId`, the filter's own
 * detection, the rule's `blasphemy` detection (the rules-only or rules-and-Qwen estimate that applies),
 * and, when `qwenAvailable`, Qwen categorizing each expected finding.
 */
export function filmScanTime(estimate: AudioFilterEstimate, times: AudioScanTimeEstimates,
  transcriberId: string, qwenAvailable: boolean, blasphemy?: AudioBlasphemyEstimate): FilmScanTime {
  const rate = times.transcriber_seconds_per_audio_hour[transcriberId];
  const transcription = rate === undefined ? null : rate * FILM_HOURS;
  const detection = estimate.seconds_per_audio_hour * FILM_HOURS;
  const blasphemyTime = (blasphemy?.seconds_per_audio_hour ?? 0) * FILM_HOURS;
  const findingsPerHour = estimate.findings_per_hour + (blasphemy?.findings_per_hour ?? 0);
  const categorization = qwenAvailable
    ? times.qwen_load_seconds + findingsPerHour * FILM_HOURS * times.qwen_categorization_seconds_per_finding
    : 0;
  return { transcription, detection, blasphemy: blasphemyTime, categorization,
    total: (transcription ?? 0) + detection + blasphemyTime + categorization };
}

/**
 * The Advanced metrics strip for one filter: recall, precision, false flags per hour and memory,
 * plus a note when the estimate comes from a partial sample.
 */
export function ModelEstimate({ id, estimate }: { id?: string; estimate: AudioFilterEstimate }) {
  const falsePerHour = estimate.false_flags_per_hour;
  const items: [string, string][] = [
    ["Recall", percent(estimate.recall)],
    ["Precision", percent(estimate.precision)],
    ["", `${falsePerHour < 10 ? falsePerHour.toFixed(1).replace(/\.0$/, "") : Math.round(falsePerHour)} false/h`],
    ["Memory", formatMemory(estimate.memory_mb)],
  ];
  const sample = estimate.sample === "partial";
  return <span id={id} className="model-estimate">
    <span className="visually-hidden">Estimated recall {percent(estimate.recall)}, precision {percent(estimate.precision)},{" "}
      {items[2][1].replace("false/h", "false flags per hour")}, memory {formatMemory(estimate.memory_mb)}
      {sample ? ", measured on a partial sample" : ""}.</span>
    {items.map(([label, value], index) => <span key={index} className="model-estimate-item" aria-hidden="true">
      {label && <>{label} </>}<b>{value}</b>
    </span>)}
    {sample && <span className="model-estimate-item" data-kind="sample" aria-hidden="true">Partial sample</span>}
  </span>;
}
