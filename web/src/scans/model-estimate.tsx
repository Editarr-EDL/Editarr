import type { AudioFilterEstimate } from "../api/api-system-types";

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
