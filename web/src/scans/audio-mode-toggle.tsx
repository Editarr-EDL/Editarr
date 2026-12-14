import { useRef, type KeyboardEvent } from "react";
import type { AudioMode } from "./use-audio-sensitivity";

const MODES: { id: AudioMode; label: string }[] = [{ id: "simple", label: "Simple" }, { id: "advanced", label: "Advanced" }];

export const audioModeTabId = (mode: AudioMode) => `new-scan-audio-mode-${mode}`;

/**
 * Segmented Simple | Advanced tabs for the Audio section header, controlling the tab panel `panelId`.
 * Arrow keys, Home and End move between tabs and select them; only the selected tab is in the Tab order.
 */
export function AudioModeToggle({ value, onChange, panelId, disabled = false }: {
  value: AudioMode;
  onChange: (mode: AudioMode) => void;
  panelId: string;
  disabled?: boolean;
}) {
  const tabs = useRef<Partial<Record<AudioMode, HTMLButtonElement | null>>>({});
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = MODES.findIndex((mode) => mode.id === value);
    const next = event.key === "ArrowRight" ? MODES[(index + 1) % MODES.length]
      : event.key === "ArrowLeft" ? MODES[(index + MODES.length - 1) % MODES.length]
        : event.key === "Home" ? MODES[0] : event.key === "End" ? MODES[MODES.length - 1] : null;
    if (!next) return;
    event.preventDefault();
    onChange(next.id);
    tabs.current[next.id]?.focus();
  };
  return <div className="audio-mode-toggle" role="tablist" aria-label="Audio settings" onKeyDown={disabled ? undefined : onKeyDown}>
    {MODES.map((mode) => <button key={mode.id} ref={(element) => { tabs.current[mode.id] = element; }} type="button" role="tab"
      id={audioModeTabId(mode.id)} aria-selected={value === mode.id} aria-controls={panelId} tabIndex={value === mode.id ? 0 : -1}
      disabled={disabled} onClick={() => onChange(mode.id)}>{mode.label}</button>)}
  </div>;
}
