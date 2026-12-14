import { useState } from "react";
import type { AudioSensitivityRule, ScanCapabilities } from "../api/api-system-types";
import { readUserValue, writeUserValue } from "../shared/user-storage";
import { buildModelOptions, type ModelOption } from "./model-catalog";

export type AudioMode = "simple" | "advanced";

/** Per-account storage name for the last Audio mode (`editarr.user.<id>.new-scan.audio-mode`). */
export const AUDIO_MODE_STORAGE = "new-scan.audio-mode";

/** Whether a rule can run here: the server marks it available and offers its id as an available filter. */
export function ruleAvailable(rule: AudioSensitivityRule, options: ModelOption[]): boolean {
  return rule.available && options.some((option) => option.id === rule.id && option.available);
}

/** The available rule nearest `targetId` in slider order, preferring the more precise side on a tie. */
export function nearestAvailableRule(rules: AudioSensitivityRule[], available: Set<string>, targetId?: string): string {
  const target = Math.max(0, rules.findIndex((rule) => rule.id === targetId));
  for (let distance = 0; distance < rules.length; distance++) {
    for (const index of [target - distance, target + distance]) {
      const rule = rules[index];
      if (rule && available.has(rule.id)) return rule.id;
    }
  }
  return "";
}

/**
 * Audio mode and sensitivity rule for the New Scan form. Simple mode needs at least one available rule;
 * otherwise the form stays in Advanced. The chosen mode is remembered per account. The selected rule
 * falls back to the server's default, or the nearest available rule, until the user picks one.
 */
export function useAudioSensitivity(capabilities: ScanCapabilities | null) {
  const [preferredMode, setPreferredMode] = useState<AudioMode>(() =>
    (readUserValue(AUDIO_MODE_STORAGE) === "advanced" ? "advanced" : "simple"));
  const [chosenRule, setRule] = useState("");
  const sensitivity = capabilities?.audio_sensitivity;
  const rules = sensitivity?.rules ?? [];
  const ruleOptions = buildModelOptions("sensitivity", capabilities, { defaultId: sensitivity?.default });
  const available = new Set(rules.filter((rule) => ruleAvailable(rule, ruleOptions)).map((rule) => rule.id));
  const simpleAvailable = available.size > 0;
  const rule = available.has(chosenRule) ? chosenRule : nearestAvailableRule(rules, available, sensitivity?.default);

  const setMode = (next: AudioMode) => {
    setPreferredMode(next);
    writeUserValue(AUDIO_MODE_STORAGE, next);
  };

  return {
    mode: simpleAvailable ? preferredMode : "advanced" as AudioMode,
    setMode, simpleAvailable, rules, ruleOptions, available, rule, setRule,
    defaultRule: sensitivity?.default ?? "",
  };
}

export type AudioSensitivityState = ReturnType<typeof useAudioSensitivity>;
