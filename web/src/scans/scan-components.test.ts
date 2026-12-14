import { describe, expect, it } from "vitest";

import type { Scan, ScanStageCoverage } from "../api/api-scan-types";
import { scanOptionsSummary } from "./scan-components";

const scan = {
  scan_mode: "content", manual: false, scan_audio: false, scan_video: true,
  video_model: "qwen3-vl-8b", coarse_scan_enabled: true, coarse_scan_interval: 5,
  qwen_summaries_per_segment: 4, qwen_segment_join_gap_seconds: 3,
  media_source_name: "Remux-2160p", mcf_document: null,
} as Scan;

function coverage(
  stage: string,
  status: ScanStageCoverage["status"],
  scannerVersion: string | null = null,
  executionId = "attempt-1",
): ScanStageCoverage {
  return {
    stage, execution_id: executionId, status, source: "generated",
    release_version: null, scanner_behavior_version: scannerVersion, build_revision: null,
    model_id: null, model_revision: null, model_digest: null, quantization: null,
    effective_settings: null, intervals: null, sampling_seconds: null,
  };
}

describe("scan provenance summary", () => {
  it("omits missing historical coverage and scanner version", () => {
    expect(scanOptionsSummary(scan)).toMatch(/Join gaps 3s · Remux-2160p$/);
  });

  it("omits completed and unknown steps and shows a recorded scanner version", () => {
    const summary = scanOptionsSummary({
      ...scan, scanner_behavior_version: null,
      stage_coverage: [
        coverage("visual", "unknown", "requested-version"),
        coverage("visual_qwen", "unknown"),
        ...Array.from({ length: 17 }, (_, i) => coverage(`visual_qwen:scene_${i}`, "complete", "scanner-1")),
      ],
    });
    expect(summary).toMatch(/Remux-2160p · Scanner scanner-1$/);
    expect(summary).not.toMatch(/visual[_:]|unknown|complete/i);
  });

  it("omits unknown audio provenance and its scanner placeholder", () => {
    const summary = scanOptionsSummary({
      ...scan, scan_audio: true, scan_video: false, scanner_behavior_version: " Unknown ",
      stage_coverage: [coverage("audio_qwen", "unknown"), coverage("audio_scan", "unknown")],
    });
    expect(summary).not.toMatch(/Coverage|audio_qwen:|audio_scan:|Scanner unknown/i);
  });

  it("omits resolved visual retries and scenes with no remaining enrichment work", () => {
    const finished = "attempt-0";
    const failed = "attempt-9";
    const cached = { skip_reason: "cached_result" };
    const noInputs = { skip_reason: "no_inputs" };
    const summary = scanOptionsSummary({
      ...scan,
      stage_coverage: [
        coverage("visual", "complete", "scanner-1", finished),
        coverage("visual", "partial", "scanner-1", failed),
        coverage("visual_qwen", "unknown", "scanner-1", finished),
        coverage("visual_qwen", "partial", "scanner-1", failed),
        { ...coverage("visual_qwen:scene_0000", "partial", "scanner-1", finished), effective_settings: cached },
        coverage("visual_qwen:scene_0000", "complete", "scanner-1", failed),
        { ...coverage("visual_qwen:scene_0001", "partial", "scanner-1", finished), effective_settings: cached },
        { ...coverage("visual_qwen:scene_0002", "disabled", "scanner-1", finished), effective_settings: noInputs },
        coverage("visual_qwen:scene_0003", "complete", "scanner-1", finished),
        coverage("visual_qwen:scene_0003", "partial", "scanner-1", failed),
      ],
    });
    expect(summary).toMatch(/Remux-2160p · Scanner scanner-1$/);
    expect(summary).not.toMatch(/visual[_:]|unknown|partial|disabled/i);
  });

  it("shows one partial visual enrichment summary for completed and unresolved scenes", () => {
    const summary = scanOptionsSummary({
      ...scan,
      stage_coverage: [
        coverage("visual", "partial"),
        coverage("visual", "partial", null, "attempt-2"),
        coverage("visual_qwen", "partial"),
        coverage("visual_qwen:scene_0000", "complete"),
        coverage("visual_qwen:scene_0001", "partial"),
        coverage("visual_qwen:scene_0002", "failed"),
      ],
    });
    expect(summary).toMatch(/Remux-2160p · visual: partial, visual_qwen: partial$/);
  });

  it("keeps scene failures when no completed visual execution resolves competing attempts", () => {
    const summary = scanOptionsSummary({
      ...scan,
      stage_coverage: [
        coverage("visual_qwen", "complete"),
        coverage("visual_qwen:scene_0000", "complete"),
        coverage("visual_qwen:scene_0000", "failed", null, "attempt-2"),
        { ...coverage("visual_qwen:scene_0001", "disabled"), effective_settings: { skip_reason: "no_inputs" } },
      ],
    });
    expect(summary).toMatch(/Remux-2160p · visual_qwen: failed$/);
  });

  it("retains prior incomplete scene evidence when cache reuse cannot establish coverage", () => {
    const summary = scanOptionsSummary({
      ...scan,
      stage_coverage: [
        coverage("visual", "complete", null, "attempt-2"),
        coverage("visual_qwen:scene_0000", "failed"),
        {
          ...coverage("visual_qwen:scene_0000", "partial", null, "attempt-2"),
          effective_settings: { skip_reason: "cached_result" },
        },
      ],
    });
    expect(summary).toMatch(/Remux-2160p · visual_qwen: partial$/);
  });

  it("keeps actionable coverage and prefers the recorded scan-level version", () => {
    expect(scanOptionsSummary({
      ...scan, scanner_behavior_version: "scanner-2",
      stage_coverage: [
        coverage("audio.transcription", "partial"),
        coverage("audio_qwen", "failed"),
        coverage("visual", "complete", "scanner-1"),
      ],
    })).toMatch(/audio\.transcription: partial, audio_qwen: failed · Scanner scanner-2$/);
  });

  it("omits the scanner label when completed stages give conflicting versions", () => {
    expect(scanOptionsSummary({
      ...scan, scanner_behavior_version: "unknown",
      stage_coverage: [
        coverage("visual", "complete", "scanner-1"),
        coverage("visual_qwen:scene_0005", "complete", "scanner-2"),
      ],
    })).toMatch(/Join gaps 3s · Remux-2160p$/);
  });
});

describe("scan analysis details", () => {
  it.each([
    ["sensitivity_very_thorough", "whisper transcriber · Very thorough sensitivity"],
    ["cbx_profanity_17m", "whisper transcriber · CobuildX profanity 17M filter"],
    ["glin_profanity", "whisper transcriber · glin_profanity filter"],
  ])("names the %s audio filter", (audioFilter, text) => {
    const audioScan = { ...scan, scan_audio: true, scan_video: false, audio_model: "whisper", audio_filter: audioFilter,
      analyzed_audio_selection: null, requested_audio_selection: null, status: "completed" } as Scan;
    expect(scanOptionsSummary(audioScan)).toMatch(new RegExp(`^${text} · `));
  });
});
