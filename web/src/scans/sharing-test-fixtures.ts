import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import type { LegacySharingPreview, PublicationJob, SharingContext, SharingPreview } from "../api/api-community-sharing";

export function sharingPreviewFixture(kind = "ai"): LegacySharingPreview {
  const file = kind === "tracked" ? "donation-artifact-filter-details.json" : "donation-artifacts-v2.json";
  const vectors = JSON.parse(readFileSync("../tests/fixtures/community/" + file, "utf8"));
  const encoded = vectors.cases[kind];
  const artifact = JSON.parse(gunzipSync(Buffer.from(encoded.artifact, "base64")).toString("utf8"));
  const manifest = JSON.parse(Buffer.from(encoded.manifest, "base64").toString("utf8"));
  return {
    previewId: `preview-${kind}`, expiresAt: 1900000000,
    terms: { version: artifact.sharing_terms, text: "Contributions and public notes may be copied, shared and modified with original attribution. Authors cannot withdraw contributions; operators may moderate availability." },
    preview: { artifact, manifest, artifact_digest: manifest.artifact_digest, manifest_digest: "b".repeat(64),
      exclusions: ["derived", "retimed"].includes(kind) ? [{ event_id: "event-2", reason: "other_audio_track", channel: "audio" }] : [],
      warnings: artifact.audio_association === "unknown" ? ["audio_track_unknown"] : [] },
  };
}
export function sharingContextFixture(kind = "ai"): SharingContext {
  const preview = sharingPreviewFixture(kind);
  const identity = preview.preview.artifact.matching?.media ?? null;
  return { sourceOwnerId: 1, name: preview.preview.artifact.name, mediaIdentity: identity, durationSeconds: 10,
    audioSources: [{ scanId: "scan-a", track: { stream_index: 1, language: "en", title: "English actually analyzed", codec: "aac", channels: 2,
      disposition: 1, time_base: "1/48000", start_seconds: 0, duration_seconds: 10 } }],
    sourceTerms: [], jobs: [], terms: preview.terms, accessVerified: true, accessError: null };
}

export const planesTmdbUrl = "https://www.themoviedb.org/movie/2609-planes-trains-and-automobiles";

export function submissionPreviewFixture(): SharingPreview {
  const vector = JSON.parse(readFileSync("../community-service/test/fixtures/community-v3/artifact-v3.json", "utf8"));
  const work = { ...vector.artifact.work, tmdb: "2609", title: "Planes, Trains and Automobiles", year: 1987 };
  const entries = vector.artifact.entries.filter((entry: { kind: string }) => entry.kind === "support");
  return {
    version: 1, previewId: "preview-submission", expiresAt: 1900000000, terms: sharingPreviewFixture().terms,
    preview: { artifact: { ...vector.artifact, work, entries }, manifest: vector.manifest,
      artifact_digest: vector.artifactDigest, manifest_digest: "b".repeat(64), warnings: [] },
    estimates: { approximate: true, newFilters: 2, confirmations: 0, adjustments: 0 },
    versionChoice: { choice: "alias" as const, aliasId: "theatrical", label: "Theatrical" },
    work, entryCount: entries.length, warnings: [],
  };
}
export const pendingPublication: PublicationJob = {
  ownerId: 1, actorId: 1, contributorId: "original-contributor",
  operationId: "publish-original",
  artifactDigest: "a".repeat(64), state: "pending", phase: "awaiting_send", cancelRequested: false,
  errorCode: null, result: null,
};
