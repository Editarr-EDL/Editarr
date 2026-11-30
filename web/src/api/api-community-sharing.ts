import { apiRequest } from "./api-transport";
import { CommunityApiError } from "./api-community";
import type { MediaIdentity, EntityType, IdentityProvider, EpisodeNumber } from "./api-media-identity";
import type { AudioTrack } from "./api-audio-tracks";
import { runtimeApiBasePath } from "../shared/runtime-urls";
import type { MasterSharingSummary, VersionChoice } from "./api-community-master-types";

export type SharingSource = { kind: "scan" | "review"; id: string };
export type PublicationJob = {
  ownerId: number | null; actorId: number | null; contributorId: string;
  operationId: string; artifactDigest: string;
  state: "pending" | "paused" | "published" | "rejected" | "cancelled" | "cancel_pending";
  phase: string; cancelRequested: boolean; errorCode: string | null;
  result: { committedAt: number } | null;
};
export type SharingContext = {
  sourceOwnerId: number | null;
  name: string; mediaIdentity: MediaIdentity | null; durationSeconds: number | null;
  mediaIdentitySource?: "confirmed" | "jellyfin" | null;
  audioSources: { scanId: string; track: AudioTrack | null }[];
  sourceTerms: { authorId: string; termsVersion: string }[];
  jobs: PublicationJob[]; terms: { version: string; text: string };
  accessVerified: boolean; accessError: string | null;
};
export type SharingFinding = {
  event_id: string; start_seconds: number; end_seconds: number;
  source?: "audio" | "visual" | "manual" | "derived";
  channel: string; category: string | null; subcategory: string | null; note: string | null;
  manual?: { added: boolean | null; edited: boolean | null } | null;
};
type SharingPreviewBase = Partial<MasterSharingSummary> & {
  version?: 1;
  previewId: string; expiresAt: number; terms: { version: string; text: string };
};
type PreviewPayload = {
  artifact_digest: string; manifest_digest: string;
  exclusions?: { event_id: string; reason: string; channel?: string }[]; warnings: string[];
};
export type LegacySharingPreview = SharingPreviewBase & {
  preview: PreviewPayload & {
    artifact: {
      schemaVersion?: never; name: string; kind: string; submission_id: string; source_revision: number;
      author: { contributor_id: string; key_id: string };
      audio_association: string;
      analyzed_audio: { language: string | null; description: string | null } | null;
      matching?: { media: MediaIdentity };
      findings: SharingFinding[];
      coverage: { channel: string; state: string }[];
    };
    manifest: { summary: { total: number } };
  };
};
export type SubmissionWork = MasterSharingSummary["work"] & {
  kind: "movie" | "episode"; season: number | null; episode: number | null; lastEpisode: number | null;
};
type SubmissionSharingPreview = SharingPreviewBase & {
  preview: PreviewPayload & {
    artifact: {
      schemaVersion: "community-artifact-3";
      author: { contributorId: string; keyId: string };
      work: SubmissionWork;
      entries: {
        kind: "support" | "dispute" | "coverage_negative";
        category: string; subcategory: string | null; expression: string | null;
      }[];
    };
    manifest: { artifact_schema_version: "community-artifact-3" };
  };
};
export type SharingPreview = LegacySharingPreview | SubmissionSharingPreview;
export type PublicMediaReference = {
  provider: IdentityProvider; entity_type: EntityType; reference: string;
  series_reference?: string; episode_numbers?: EpisodeNumber[];
};
export type SharingDraft = {
  name: string; identity_confirmed: boolean; media: PublicMediaReference | null;
  audio_source_scan_id: string | null;
  /** Master set to project against; null uses the account's link for the source's local version. */
  link_id: string | null;
  version_choice: VersionChoice;
};

async function request<Result>(path: string, init?: RequestInit): Promise<Result> {
  let response: Response;
  try { response = await apiRequest(`${runtimeApiBasePath()}/community/${path}`, init); }
  catch (reason) {
    if (reason instanceof Error && reason.name === "AbortError") throw reason;
    throw new CommunityApiError("network_unavailable", true, 0);
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new CommunityApiError(typeof body?.code === "string" ? body.code : "remote_error",
    body?.retryable === true, response.status);
  if (!body || typeof body !== "object" || Array.isArray(body)) throw new CommunityApiError("invalid_response", false, response.status);
  return body as Result;
}
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const sourcePath = (source: SharingSource) => `sharing/sources/${source.kind}/${encodeURIComponent(source.id)}`;
export const fetchSharingContext = (source: SharingSource, signal?: AbortSignal) => request<SharingContext>(sourcePath(source), { signal });

const nullableText = (value: unknown) => value === null || typeof value === "string";

function hasPreviewArtifact({ artifact, exclusions }: SharingPreview["preview"]) {
  if (!artifact || (exclusions !== undefined && (!Array.isArray(exclusions) || !exclusions.every((item) =>
    item && typeof item.reason === "string" && (item.channel === undefined || typeof item.channel === "string"))))) return false;
  if (artifact.schemaVersion === "community-artifact-3") {
    return typeof artifact.work?.title === "string" && typeof artifact.author?.contributorId === "string" &&
      Array.isArray(artifact.entries) && artifact.entries.every((entry) =>
        entry && typeof entry.kind === "string" && typeof entry.category === "string" && nullableText(entry.subcategory));
  }
  return artifact.schemaVersion === undefined && typeof artifact.name === "string" &&
    typeof artifact.author?.contributor_id === "string" && Array.isArray(artifact.findings) &&
    artifact.findings.every((finding) => finding && nullableText(finding.category) &&
      nullableText(finding.subcategory) && nullableText(finding.note));
}

export async function prepareSharingPreview(source: SharingSource, draft: SharingDraft, signal?: AbortSignal) {
  const value = await request<SharingPreview>(`${sourcePath(source)}/preview`, { ...post(draft), signal });
  const { preview } = value;
  if (typeof value.previewId !== "string" || typeof value.terms?.text !== "string" ||
    (value.versionChoice && typeof value.versionChoice.label !== "string") ||
    !Array.isArray(preview?.warnings) || !preview.warnings.every((warning) => typeof warning === "string") ||
    !hasPreviewArtifact(preview)) {
    throw new CommunityApiError("invalid_response", false, 200);
  }
  return value;
}
export const approveSharingPreview = (previewId: string, signal?: AbortSignal) => request<PublicationJob>(`sharing/previews/${encodeURIComponent(previewId)}/approve`, { ...post({ confirmed: true }), signal });
export const discardSharingPreview = (previewId: string, signal?: AbortSignal) => request<{ discarded: boolean }>(`sharing/previews/${encodeURIComponent(previewId)}`, { method: "DELETE", signal });
export const checkPublication = (operationId: string, signal?: AbortSignal) => request<PublicationJob>(`publications/${encodeURIComponent(operationId)}/check`, { ...post({}), signal });
export const retryPublication = (operationId: string, signal?: AbortSignal) => request<PublicationJob>(`publications/${encodeURIComponent(operationId)}/retry`, { ...post({ confirmed: true }), signal });
export const cancelPublication = (operationId: string, signal?: AbortSignal) => request<PublicationJob>(`publications/${encodeURIComponent(operationId)}`, { method: "DELETE", signal });
