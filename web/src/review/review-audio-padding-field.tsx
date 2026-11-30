import { useEffect, useId, useState } from "react";
import { shiftDecimal } from "../shared/shift-decimal";

/** Edit Review-wide padding in milliseconds while keeping invalid input local. */
export function ReviewAudioPaddingField({ seconds, eligibleCount, disabled, onChange, onInvalidChange }: {
  seconds: number;
  eligibleCount: number;
  disabled: boolean;
  onChange: (seconds: number) => void;
  onInvalidChange: (invalid: boolean) => void;
}) {
  const [invalidText, setInvalidText] = useState<string | null>(null);
  const headingId = useId();
  const descriptionId = useId();
  const errorId = useId();
  const milliseconds = shiftDecimal(seconds, 3);
  useEffect(() => () => onInvalidChange(false), [onInvalidChange]);

  const update = (text: string, value: number) => {
    const invalid = !Number.isFinite(value) || value < 0;
    setInvalidText(invalid ? text : null);
    onInvalidChange(invalid);
    if (!invalid) onChange(shiftDecimal(value, -3));
  };
  return <section className="review-audio-padding" aria-labelledby={headingId}>
    <div>
      <h3 id={headingId}>Audio padding</h3>
      <p id={descriptionId} className="muted-copy">Adds time before and after eligible audio findings in this review.</p>
      {eligibleCount > 0 && <p className="muted-copy" aria-live="polite">
        {eligibleCount} eligible audio {eligibleCount === 1 ? "finding" : "findings"}
      </p>}
    </div>
    <label className="field review-audio-padding-input">
      <span>Milliseconds per side</span>
      <input type="number" min={0} step="any" inputMode="decimal" required value={invalidText ?? String(milliseconds)}
        disabled={disabled} aria-invalid={invalidText !== null || undefined}
        aria-describedby={invalidText === null ? descriptionId : `${descriptionId} ${errorId}`}
        onChange={(event) => update(event.target.value, event.target.valueAsNumber)} />
    </label>
    {invalidText !== null && <p className="form-error" id={errorId} role="alert">Enter a nonnegative number of milliseconds.</p>}
  </section>;
}
