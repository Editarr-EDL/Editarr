import type { AudioFilterEstimate, ModelCapability, ScanCapabilities, ScanModelCapability } from "../api/api-system-types";
import { fallbackCopy, MODEL_COPY } from "./model-catalog-copy";
import { defaultModelId } from "./model-options";

export type ModelRole = "transcriber" | "filter" | "sensitivity" | "video" | "severity";
export type ModelStatus =
  | { kind: "built_in" }
  | { kind: "ready"; bytesTotal: number | null }
  | { kind: "download"; bytesTotal: number | null }
  | { kind: "downloading"; bytesDownloaded: number | null; bytesTotal: number | null }
  | { kind: "failed"; detail: string | null }
  | { kind: "unavailable"; reason: string };

export interface ModelOption {
  id: string;
  name: string;
  variant?: string;
  description: string;
  detects: string[];
  reports: string[];
  bestFor?: string;
  badges: string[];
  recommended: boolean;
  isDefault: boolean;
  available: boolean;
  status: ModelStatus;
  /** Measured recall, precision and cost, for audio filters and sensitivity rules. */
  estimate?: AudioFilterEstimate;
}

/** Sensitivity rule ids in slider order; the backend lists them in `audio_filters` beside single filters. */
export const SENSITIVITY_RULE_IDS = ["sensitivity_precise", "sensitivity_careful", "sensitivity_balanced",
  "sensitivity_thorough", "sensitivity_very_thorough", "sensitivity_maximum"];

/** Whether an `audio_filters` id is a Simple-mode sensitivity rule rather than a single filter. */
export function isSensitivityRule(id: string, capabilities?: ScanCapabilities | null): boolean {
  return id.startsWith("sensitivity_") || Boolean(capabilities?.audio_sensitivity?.rules.some((rule) => rule.id === id));
}

/** Each role's selectable list and the backend ids it may hold, in the backend's selection order. */
const ROLES: Record<ModelRole, { list: keyof Pick<ScanCapabilities, "audio_models" | "audio_filters" | "video_models" | "qwen_models">; ids: string[] }> = {
  transcriber: {
    list: "audio_models",
    ids: ["whisper", "mlx_whisper", "whisper_turbo", "mlx_whisper_turbo", "apple_speech", "cohere_transcribe",
      "cohere_transcribe_nano"],
  },
  filter: {
    list: "audio_filters",
    ids: ["better_profanity", "glin_profanity", "alt_profanity_check", "enguard_tiny_2m", "enguard_tiny_8m",
      "enguard_small_32m", "uget_sexual_content", "cbx_profanity_17m", "qwen"],
  },
  sensitivity: { list: "audio_filters", ids: SENSITIVITY_RULE_IDS },
  video: {
    list: "video_models",
    ids: ["qwen3-vl-8b", "qwen3-vl-4b", "qwen38-27b", "nudenet", "image_safety_gate", "siglip2_moderation_nsfw",
      "siglip2_moderation_violence", "shieldstral", "d1-3b"],
  },
  severity: {
    list: "qwen_models",
    ids: ["qwen3-vl-8b-instruct-4bit", "qwen3-vl-4b-instruct-4bit", "qwen38-27b-instruct-4bit"],
  },
};

/** Description models share artifacts with the matching video detector, which carries their download state. */
const SEVERITY_ARTIFACT: Record<string, string> = {
  "qwen3-vl-8b-instruct-4bit": "qwen3-vl-8b",
  "qwen3-vl-4b-instruct-4bit": "qwen3-vl-4b",
  "qwen38-27b-instruct-4bit": "qwen38-27b",
};
const SEVERITY_ENRICHMENT = "qwen3_vl";
const QWEN_FILTER = "qwen";

const REASONS: Record<string, string> = {
  unsupported_platform: "Not supported on this server’s operating system",
  unsupported_architecture: "Not supported on this server’s processor architecture",
  unsupported_os_version: "Needs a newer operating system version",
  missing_package: "A required package isn’t installed on this server",
  missing_provider: "ONNX Runtime’s CPU provider isn’t available on this server",
  deferred_gap: "Not available on Windows or Linux yet",
  unsupported_dependency_version: "An installed dependency on this server is too old",
};

const MODEL_REASONS: Record<string, Record<string, string>> = {
  apple_speech: {
    unsupported_os_version: "Needs macOS 26 or later",
    missing_package: "Needs the Editarr macOS app or Command Line Tools with a macOS 26 SDK",
  },
  "d1-3b": { unsupported_dependency_version: "Needs transformers 5.14 or newer on this server" },
  cohere_transcribe: { unsupported_dependency_version: "Needs transformers 5.27 or newer on this server" },
  cohere_transcribe_nano: { unsupported_dependency_version: "Needs transformers 5.27 or newer on this server" },
};

/**
 * Readable text for a capability `reason` code. Pass `modelId` for model-specific wording
 * (Apple Speech's macOS requirements, the transformers release d1-3B and Cohere need); unknown codes stay readable.
 */
export function unavailableReasonText(reason: string | null, modelId?: string): string {
  if (!reason) return "Unavailable on this server";
  const specific = modelId ? MODEL_REASONS[modelId]?.[reason] : undefined;
  return specific ?? REASONS[reason] ?? `Unavailable on this server (${reason.replace(/_/g, " ")})`;
}

function downloadStatus(capability: ModelCapability | undefined): ModelStatus {
  const download = capability?.download;
  if (!download) return { kind: "ready", bytesTotal: null };
  if (capability.weight_requirement === "none" || download.state === "not_required") return { kind: "built_in" };
  switch (download.state) {
    case "ready": return { kind: "ready", bytesTotal: download.bytes_total };
    case "not_downloaded": return { kind: "download", bytesTotal: download.bytes_total };
    case "downloading": return { kind: "downloading", bytesDownloaded: download.bytes_downloaded, bytesTotal: download.bytes_total };
    case "cancelled": return { kind: "failed", detail: "Download was cancelled. Restart it in Settings › Models." };
    default: return { kind: "failed", detail: download.error_detail || download.error_code };
  }
}

/** The video detector record carrying a description model's download state (its artifact is shared). */
const qwenArtifact = (qwenModelId: string, byId: Map<string, ModelCapability>) => {
  const detector = SEVERITY_ARTIFACT[qwenModelId];
  return detector ? byId.get(detector) : undefined;
};

/**
 * The capability records deciding one option's availability and download state. The Qwen filter loads the
 * selected description model (`qwenModelId`), so its download state follows that model's artifact.
 */
function joinCapabilities(role: ModelRole, id: string, byId: Map<string, ModelCapability>, qwenModelId: string | null) {
  if (role === "severity") {
    return { availability: byId.get(SEVERITY_ENRICHMENT), download: qwenArtifact(id, byId) ?? byId.get(SEVERITY_ENRICHMENT) };
  }
  if (role === "filter" && id === QWEN_FILTER && qwenModelId) {
    return { availability: byId.get(id), download: qwenArtifact(qwenModelId, byId) ?? byId.get(id) };
  }
  return { availability: byId.get(id), download: byId.get(id) };
}

/** The measured estimate for a filter or rule id, from `audio_filter_estimates` or the rule itself. */
function estimateFor(role: ModelRole, id: string, capabilities: ScanCapabilities): AudioFilterEstimate | undefined {
  if (role === "filter") return capabilities.audio_filter_estimates?.[id];
  if (role === "sensitivity") return capabilities.audio_sensitivity?.rules.find((rule) => rule.id === id)?.estimate;
  return undefined;
}

/**
 * Build picker options for one role from ScanCapabilities. Offered models come from the role's list
 * (the filter and sensitivity roles split `audio_filters` into single filters and voting rules);
 * `model_capabilities` adds availability, download state and size, plus the role's unavailable models
 * with readable reasons. `defaultId` overrides which option is marked Default. For the filter role,
 * `qwenModelId` is the selected description model, whose artifact the Qwen filter downloads and loads;
 * without it, the default description model is assumed, as the backend does.
 */
export function buildModelOptions(role: ModelRole, capabilities: ScanCapabilities | null | undefined,
  options: { defaultId?: string; qwenModelId?: string } = {}): ModelOption[] {
  if (!capabilities) return [];
  const { list, ids } = ROLES[role];
  const rule = (id: string) => isSensitivityRule(id, capabilities);
  const offered: ScanModelCapability[] = (capabilities[list] ?? []).filter((model) =>
    role === "sensitivity" ? rule(model.id) : role !== "filter" || !rule(model.id));
  const byId = new Map((capabilities.model_capabilities ?? []).map((item) => [item.id, item]));
  const offeredIds = new Set(offered.map((model) => model.id));
  const defaultId = options.defaultId ?? defaultModelId(offered);
  const qwenModelId = options.qwenModelId || defaultModelId(capabilities.qwen_models ?? []);
  const missing: ScanModelCapability[] = role === "severity" ? [] : ids
    .filter((id) => !offeredIds.has(id) && byId.get(id)?.availability === "unavailable")
    .map((id) => byId.get(id)!);

  return [...offered, ...missing].map((model) => {
    const joined = joinCapabilities(role, model.id, byId, qwenModelId);
    const available = offeredIds.has(model.id) && joined.availability?.availability !== "unavailable";
    const copy = MODEL_COPY[model.id] ?? fallbackCopy(model.display_name);
    const reasonId = role === "severity" ? SEVERITY_ENRICHMENT : model.id;
    const estimate = estimateFor(role, model.id, capabilities);
    return {
      id: model.id,
      ...copy,
      recommended: available && Boolean(model.recommended),
      isDefault: model.id === defaultId,
      available,
      status: available ? downloadStatus(joined.download)
        : { kind: "unavailable", reason: unavailableReasonText(joined.availability?.reason ?? null, reasonId) },
      ...(estimate ? { estimate } : {}),
    };
  });
}
