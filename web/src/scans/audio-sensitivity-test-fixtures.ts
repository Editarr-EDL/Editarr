import type { AudioFilterEstimate, AudioSensitivityRule, ModelCapability, ScanCapabilities } from "../api/api-system-types";

type Row = [recall: number, sexual: number, profanity: number, precision: number, falsePerHour: number, memoryMb: number, secondsPerHour: number];
const estimate = ([recall, sexual, profanity, precision, falsePerHour, memoryMb, secondsPerHour]: Row,
  sample: AudioFilterEstimate["sample"] = "full"): AudioFilterEstimate => ({
  recall, recall_sexual: sexual, recall_profanity: profanity, precision, false_flags_per_hour: falsePerHour,
  memory_mb: memoryMb, seconds_per_audio_hour: secondsPerHour,
  findings_per_hour: Math.round((falsePerHour / (1 - precision)) * 10) / 10, sample,
});

/** Evaluation estimates from docs/model-development.md, as the backend reports them. */
export const filterEstimates: Record<string, AudioFilterEstimate> = {
  better_profanity: estimate([0.843, 0.767, 0.867, 0.785, 12.7, 60, 1.7]),
  glin_profanity: estimate([0.790, 0.721, 0.813, 0.725, 15.9, 60, 0.8]),
  alt_profanity_check: estimate([0.811, 0.650, 0.863, 0.717, 17.8, 130, 0.9]),
  enguard_tiny_2m: estimate([0.637, 0.791, 0.588, 0.463, 41.6, 420, 0.01]),
  enguard_tiny_8m: estimate([0.600, 0.786, 0.540, 0.506, 30.9, 550, 0.01]),
  enguard_small_32m: estimate([0.543, 0.732, 0.482, 0.537, 22.4, 860, 0.01]),
  uget_sexual_content: estimate([0.748, 0.799, 0.732, 0.604, 27.1, 2900, 1.1]),
  cbx_profanity_17m: estimate([0.742, 0.539, 0.808, 0.823, 7.6, 1900, 0.25]),
  qwen: estimate([0.875, 0.758, 0.947, 0.868, 15.4, 7700, 2100], "partial"),
};

const member = (filter: string, threshold: number | null = null) => ({ filter, threshold });
const words = ["better_profanity", "glin_profanity", "alt_profanity_check"].map((id) => member(id));

export const sensitivityRules: AudioSensitivityRule[] = [
  { id: "sensitivity_precise", name: "Precise", min_votes: 3, available: true, blasphemy: true,
    members: [member("enguard_tiny_2m", 0.7), member("enguard_small_32m", 0.5), member("uget_sexual_content", 0.9),
      member("cbx_profanity_17m", 0.1), ...words], estimate: estimate([0.833, 0.789, 0.847, 0.797, 12.3, 5300, 6.9]) },
  { id: "sensitivity_careful", name: "Careful", min_votes: 2, available: true, blasphemy: true,
    members: [member("enguard_tiny_2m", 0.5), member("enguard_tiny_8m", 0.3), member("cbx_profanity_17m", 0.3), words[0], words[2]],
    estimate: estimate([0.858, 0.851, 0.860, 0.674, 26.3, 2700, 4.2]) },
  { id: "sensitivity_balanced", name: "Balanced", min_votes: 1, available: true, blasphemy: true,
    members: [member("enguard_tiny_2m", 0.5), member("enguard_tiny_8m", 0.7), member("cbx_profanity_17m", 0.7), words[0]],
    estimate: estimate([0.878, 0.875, 0.879, 0.601, 38.4, 2600, 2.3]) },
  { id: "sensitivity_thorough", name: "Thorough", min_votes: 1, available: true, blasphemy: true,
    members: [member("enguard_tiny_8m", 0.3), member("uget_sexual_content", 0.9), member("cbx_profanity_17m", 0.7), words[0]],
    estimate: estimate([0.903, 0.919, 0.898, 0.501, 70.1, 4600, 4.0]) },
  { id: "sensitivity_very_thorough", name: "Very thorough", min_votes: 1, available: true, blasphemy: true,
    members: [member("enguard_tiny_2m", 0.3), member("enguard_tiny_8m", 0.3), member("cbx_profanity_17m", 0.3), ...words],
    estimate: estimate([0.925, 0.951, 0.916, 0.406, 132.1, 2700, 6.3]) },
  { id: "sensitivity_maximum", name: "Maximum", min_votes: 1, available: true, blasphemy: true,
    members: [member("enguard_tiny_2m", 0.1), member("enguard_tiny_8m", 0.1), member("enguard_small_32m", 0.1),
      member("uget_sexual_content", 0.9), member("cbx_profanity_17m", 0.1), words[0], words[1]],
    estimate: estimate([0.953, 0.984, 0.943, 0.319, 316.3, 5600, 6.4]) },
];

/** Blasphemy detection of every rule: NO BLASPHEMY rules alone and with the Qwen check. */
export const blasphemyEstimates = {
  rules: { recall: 0.548, precision: 0.831, false_flags_per_hour: 1.0, findings_per_hour: 6.0,
    seconds_per_audio_hour: 0.03, memory_mb: 1 },
  rules_and_qwen: { recall: 0.685, precision: 0.817, false_flags_per_hour: 1.4, findings_per_hour: 7.6,
    seconds_per_audio_hour: 79, memory_mb: 7700 },
};

const filterNames: Record<string, string> = {
  better_profanity: "better-profanity", glin_profanity: "glin-profanity", alt_profanity_check: "alt-profanity-check",
  enguard_tiny_2m: "enguard tiny-guard 2M", enguard_tiny_8m: "enguard tiny-guard 8M", enguard_small_32m: "enguard small-guard 32M",
  uget_sexual_content: "uget sexual content (mBERT)", cbx_profanity_17m: "CobuildX profanity 17M", qwen: "Qwen (multilingual)",
};

const capability = (id: string, overrides: Partial<ModelCapability> = {}): ModelCapability => ({
  id, display_name: filterNames[id] ?? id, stage: "audio", availability: "available", reason: null, device: "cpu",
  weight_requirement: "on_demand", enrichment_behavior: "none",
  download: { state: "not_downloaded", bytes_downloaded: null, bytes_total: 1_200_000_000, error_code: null, error_detail: null },
  ...overrides,
});
const builtIn = { weight_requirement: "none" as const,
  download: { state: "not_required" as const, bytes_downloaded: null, bytes_total: null, error_code: null, error_detail: null } };

/**
 * Capabilities with every single filter and sensitivity rule offered, per the audio sensitivity API.
 * `unavailable` rule ids are marked unavailable in both `audio_sensitivity` and `model_capabilities`.
 */
export function sensitivityCapabilities(unavailable: string[] = []): ScanCapabilities {
  const rules = sensitivityRules.map((rule) => ({ ...rule, available: !unavailable.includes(rule.id) }));
  return {
    audio_models: [{ id: "whisper", display_name: "Whisper" }, { id: "apple_speech", display_name: "Apple Speech" }],
    audio_filters: [
      ...Object.entries(filterNames).map(([id, display_name]) => ({ id, display_name })),
      ...rules.filter((rule) => rule.available).map((rule) => ({ id: rule.id, display_name: rule.name })),
    ],
    video_models: [{ id: "nudenet", display_name: "NudeNet" }],
    qwen_models: [{ id: "qwen3-vl-8b-instruct-4bit", display_name: "Qwen3-VL 8B" }],
    model_capabilities: [
      ...["better_profanity", "glin_profanity", "alt_profanity_check"].map((id) => capability(id, builtIn)),
      ...["enguard_tiny_2m", "enguard_tiny_8m", "enguard_small_32m", "uget_sexual_content", "cbx_profanity_17m"].map((id) => capability(id)),
      ...rules.map((rule) => capability(rule.id, rule.available ? {} : { availability: "unavailable", reason: "missing_package" })),
    ],
    audio_filter_estimates: filterEstimates,
    audio_sensitivity: { default: "sensitivity_balanced", rules, blasphemy: blasphemyEstimates },
  };
}
