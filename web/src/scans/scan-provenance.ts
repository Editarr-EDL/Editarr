import type { Scan, ScanStageCoverage } from "../api/api-scan-types";

type CoverageStatus = ScanStageCoverage["status"];

const visualDescription = "visual_qwen";
const visualScenePrefix = `${visualDescription}:scene_`;
const checkpointStages = new Set(["visual", "audio_extract", "audio_scan"]);
const coveragePriority: Record<CoverageStatus, number> = {
  unknown: 0,
  complete: 1,
  disabled: 2,
  unsupported: 3,
  partial: 4,
  failed: 5,
};

function recordedVersion(value: string | null | undefined): string | null {
  const version = value?.trim();
  return version && version.toLowerCase() !== "unknown" ? version : null;
}

function noInputs(row: ScanStageCoverage): boolean {
  return row.status === "disabled" && row.effective_settings?.skip_reason === "no_inputs";
}

function worseStatus(current: CoverageStatus, next: CoverageStatus): CoverageStatus {
  return coveragePriority[next] > coveragePriority[current] ? next : current;
}

function stageStatus(
  rows: ScanStageCoverage[],
  completedExecutions: ReadonlySet<string> | undefined,
  perScene: boolean,
): CoverageStatus {
  // Execution IDs aren't chronological. A completed parent can identify the
  // resolved attempt, and otherwise any unresolved evidence still matters.
  const selected = completedExecutions
    ? rows.filter((row) => row.source === "generated" && completedExecutions.has(row.execution_id))
    : [];
  let status: CoverageStatus = "unknown";
  for (const row of selected.length ? selected : rows) {
    if (noInputs(row)) continue;
    if (perScene && selected.length && row.effective_settings?.skip_reason === "cached_result") {
      // The visual worker reuses a saved scene result. The earlier scene row
      // supplies coverage; the cache entry itself recorded no new analysis.
      const earlier = rows.filter((attempt) => attempt.source === "generated"
        && !completedExecutions?.has(attempt.execution_id)
        && attempt.effective_settings?.skip_reason !== "cached_result" && !noInputs(attempt));
      if (earlier.some((attempt) => attempt.status === "complete")) {
        status = worseStatus(status, "complete");
        continue;
      }
      if (earlier.every((attempt) => attempt.status === "unknown")) continue;
    }
    status = worseStatus(status, row.status);
  }
  return status;
}

/** Group retries and summarize visual enrichment once across all scenes. */
function notableStages(coverage: ScanStageCoverage[]) {
  const byStage = new Map<string, ScanStageCoverage[]>();
  const checkpointExecutions = new Map<string, Set<string>>();
  for (const row of coverage) {
    const existing = byStage.get(row.stage);
    if (existing) existing.push(row);
    else byStage.set(row.stage, [row]);

    if (row.source === "generated" && row.status === "complete" && checkpointStages.has(row.stage)) {
      const executions = checkpointExecutions.get(row.stage);
      if (executions) executions.add(row.execution_id);
      else checkpointExecutions.set(row.stage, new Set([row.execution_id]));
    }
  }

  const statuses = new Map<string, CoverageStatus>();
  let hasCompletedScene = false;
  let sceneIssue: CoverageStatus = "unknown";
  for (const [stage, rows] of byStage) {
    if (checkpointExecutions.has(stage)) continue;
    const perScene = stage.startsWith(visualScenePrefix);
    const parent = perScene || stage === visualDescription ? "visual" : stage === "audio_qwen" ? "audio_scan" : null;
    const status = stageStatus(rows, parent ? checkpointExecutions.get(parent) : undefined, perScene);
    if (perScene) {
      if (status === "complete") hasCompletedScene = true;
      else sceneIssue = worseStatus(sceneIssue, status);
    } else {
      statuses.set(stage, status);
    }
  }

  if (sceneIssue !== "unknown") {
    const status = hasCompletedScene ? "partial" : sceneIssue;
    statuses.set(visualDescription, worseStatus(statuses.get(visualDescription) ?? "unknown", status));
  }
  return Array.from(statuses, ([stage, status]) => ({ stage, status }))
    .filter(({ status }) => status !== "complete" && status !== "unknown");
}

/** Present noteworthy coverage and use a completed stage's version when the recorded versions agree. */
export function scanProvenanceSummary(scan: Pick<Scan, "scanner_behavior_version" | "stage_coverage">) {
  const coverage = scan.stage_coverage ?? [];
  const versions = new Set(coverage
    .filter((stage) => stage.status === "complete")
    .map((stage) => recordedVersion(stage.scanner_behavior_version))
    .filter((version) => version !== null));
  return {
    scannerVersion: recordedVersion(scan.scanner_behavior_version) ?? (versions.size === 1 ? [...versions][0] : null),
    stages: notableStages(coverage),
  };
}
