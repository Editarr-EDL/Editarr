import type {
  AcceptedCreditsProvenance,
  AcceptedCreditsReference,
  NewManualReviewFilter,
  ReviewFilter,
  ReviewMcfDocument,
  McfMetadataSeedRequest,
  ReviewRetimeResult,
  ReviewCommunityMembership,
  ReviewScanMembership,
  ReviewSynchronization,
  SavedReview,
} from "../api/api-review-types";
import type { CreditsAcceptanceResult } from "../api/api-credits-types";
import type { ManualFilterDraft } from "./review-manual-draft";
import { FALLBACK_REVIEW_AUDIO_PADDING_SECONDS } from "./review-audio-padding";

interface ReviewContent {
  name: string;
  audioPaddingSeconds: number;
  memberships: ReviewScanMembership[];
  filters: ReviewFilter[];
  filterBases: Record<string, { base: ReviewFilter; effective: ReviewFilter }>;
  mcfDocument: ReviewMcfDocument;
  synchronization: ReviewSynchronization;
  acceptedCredits: AcceptedCreditsReference | AcceptedCreditsProvenance | null;
  mcfMetadataSeed: McfMetadataSeedRequest | null;
  newManualFilters: ManualFilterDraft[];
  communityMemberships: ReviewCommunityMembership[];
}

export interface ReviewDraft extends ReviewContent {
  /** Saved review UUID, or a fresh browser-session UUID for an unsaved draft. */
  id: string;
  revision: number;
  policy_owner_id: number | null;
  policy_revision: number;
  contentRevision: number;
  edlContentRevision: number;
  mcfContentRevision: number;
  baseline: string;
  baselineState: ReviewContent;
  removedSnapshots: Record<string, ReviewFilter[]>;
  /** Freshness token for each newly included link; saved snapshots use their source UUIDs. */
  communityDraftTokens: Record<string, string>;
  /** The saved review's manual scans, whose filters may change between audio and video. */
  manualScanIds: string[];
}

function clone<T>(value: T): T {
  return structuredClone(value);
}

/** Drop derived, read-only provenance so it never marks a draft dirty. */
function comparableFilter({ label_edited: _derived, community: _community, audio_padding_eligible: _eligible, ...filter }: ReviewFilter): ReviewFilter {
  return filter;
}

function contentState(draft: ReviewContent): string {
  return JSON.stringify({
    name: draft.name,
    audioPaddingSeconds: draft.audioPaddingSeconds,
    memberships: draft.memberships,
    filters: draft.filters.map(comparableFilter),
    filterBases: Object.fromEntries(Object.entries(draft.filterBases).map(([id, pair]) => [
      id, { base: comparableFilter(pair.base), effective: comparableFilter(pair.effective) },
    ])),
    mcfDocument: draft.mcfDocument,
    synchronization: draft.synchronization,
    acceptedCredits: draft.acceptedCredits,
    mcfMetadataSeed: draft.mcfMetadataSeed,
    newManualFilters: draft.newManualFilters,
    communityMemberships: draft.communityMemberships,
  });
}

function stableId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `draft-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function filterBases(filters: ReviewFilter[], baseFilters?: ReviewFilter[]): ReviewContent["filterBases"] {
  const bases = new Map(baseFilters?.map(filter => [filter.id, filter]));
  return Object.fromEntries(filters.map(filter => [filter.id, {
    effective: clone(filter), base: clone(bases.get(filter.id) ?? filter),
  }]));
}

export function reviewDraftFilters(draft: ReviewDraft): ReviewFilter[] {
  return draft.filters.map(filter => {
    const pair = draft.filterBases[filter.id];
    if (!pair) return filter;
    return {
      ...filter,
      selected: filter.selected === pair.effective.selected ? pair.base.selected : filter.selected,
      severity: filter.severity === pair.effective.severity ? pair.base.severity : filter.severity,
    };
  });
}

/**
 * Clone server filters and carry over read-only provenance omitted by write responses.
 * A returned value wins, and label provenance only carries over while the label is unchanged.
 */
function withFilterProvenance(next: ReviewFilter[], previous: ReviewFilter[]): ReviewFilter[] {
  const previousById = new Map(previous.map((filter) => [filter.id, filter]));
  return clone(next).map((filter) => {
    const prior = previousById.get(filter.id);
    if (!prior) return filter;
    const label = !("label_edited" in filter) && "label_edited" in prior && prior.label === filter.label
      ? { label_edited: prior.label_edited } : {};
    const community = !("community" in filter) && prior.community
      && prior.community_source_id === filter.community_source_id && prior.community_filter_id === filter.community_filter_id
      ? { community: prior.community } : {};
    const padding = !("audio_padding_eligible" in filter) && "audio_padding_eligible" in prior
      && prior.source === filter.source && prior.source_scan_id === filter.source_scan_id && prior.source_finding_id === filter.source_finding_id
      ? { audio_padding_eligible: prior.audio_padding_eligible } : {};
    return { ...filter, ...label, ...community, ...padding };
  });
}

function previousBases(draft: ReviewDraft): ReviewFilter[] {
  return Object.values(draft.filterBases).map((pair) => pair.base);
}

/** Adopt server-adjusted filters and bases, preserving their read-only provenance. */
export function applyReviewFilterResult(draft: ReviewDraft, result: { filters: ReviewFilter[]; base_filters?: ReviewFilter[] }): ReviewDraft {
  const filters = withFilterProvenance(result.filters, draft.filters);
  const bases = result.base_filters && withFilterProvenance(result.base_filters, previousBases(draft));
  return { ...draft, filters, filterBases: filterBases(filters, bases) };
}

/** Create an editable review snapshot with its saved baseline.
 * @param review Saved review to edit, or null for a new draft.
 * @param name Initial name for a new draft.
 * @param initialMcfDocument Catalog metadata to seed a new draft.
 * @param defaultAudioPaddingSeconds Configured default for a new review.
 */
export function createReviewDraft(
  review: SavedReview | null,
  name = "",
  initialMcfDocument?: ReviewMcfDocument,
  defaultAudioPaddingSeconds = FALLBACK_REVIEW_AUDIO_PADDING_SECONDS,
): ReviewDraft {
  const emptyDocument: ReviewMcfDocument = {
    title: null, year: null, work_type: null, season: null, episode: null,
    source_url: null, imdb_url: null, release: null, comment: null,
    material_start_seconds: null, material_end_seconds: null,
  };
  const initialDocument = review?.mcf_document ?? initialMcfDocument ?? emptyDocument;
  const defaultStart = initialDocument.material_start_seconds ?? 0;
  const defaultEnd = initialDocument.material_end_seconds && initialDocument.material_end_seconds > defaultStart
    ? initialDocument.material_end_seconds
    : defaultStart + 1;
  const content: ReviewContent = {
    name: review?.name ?? "",
    audioPaddingSeconds: review ? review.audio_padding_seconds ?? 0 : defaultAudioPaddingSeconds,
    memberships: review?.memberships ?? [],
    filters: review?.filters ?? [],
    filterBases: filterBases(review?.filters ?? [], review?.base_filters),
    mcfDocument: initialDocument,
    synchronization: review?.synchronization ?? {
      start_seconds: defaultStart,
      end_seconds: defaultEnd,
      end_mode: "before_credits",
    },
    acceptedCredits: review?.accepted_credits ?? null,
    mcfMetadataSeed: null,
    newManualFilters: [],
    communityMemberships: (review?.community_sources ?? []).map((source) => ({ source_id: source.source_id })),
  };
  return {
    ...clone(content),
    id: review?.id ?? stableId(),
    name: review?.name ?? name,
    revision: review?.revision ?? 0,
    policy_owner_id: review?.policy_owner_id ?? null,
    policy_revision: review?.policy_revision ?? 0,
    contentRevision: review?.content_revision ?? 0,
    edlContentRevision: review?.edl_content_revision ?? 0,
    mcfContentRevision: review?.mcf_content_revision ?? 0,
    baseline: contentState(content),
    baselineState: clone(content),
    removedSnapshots: {},
    communityDraftTokens: {},
    manualScanIds: (review?.scans ?? []).filter((reference) => reference.scan.manual).map((reference) => reference.scan.id),
  };
}

/** Adopt a late default for an unsaved review while preserving any explicit edit. */
export function seedReviewDraftAudioPadding(draft: ReviewDraft, seconds: number): ReviewDraft {
  if (draft.baselineState.name || draft.baselineState.audioPaddingSeconds === seconds) return draft;
  const baselineState = { ...draft.baselineState, audioPaddingSeconds: seconds };
  return {
    ...draft,
    audioPaddingSeconds: draft.audioPaddingSeconds === draft.baselineState.audioPaddingSeconds ? seconds : draft.audioPaddingSeconds,
    baselineState,
    baseline: contentState(baselineState),
  };
}

/** A signature of a draft's editable content; revision and policy tokens are excluded. */
export function reviewDraftContentKey(draft: ReviewDraft): string {
  return contentState(draft);
}

export function isReviewDraftDirty(draft: ReviewDraft): boolean {
  return contentState(draft) !== draft.baseline;
}

/** Compare editable review content with its saved baseline, excluding its name.
 * @param draft Review draft to inspect.
 */
export function isReviewDraftContentDirty(draft: ReviewDraft): boolean {
  return contentState({ ...draft, name: "" }) !==
    contentState({ ...draft.baselineState, name: "" });
}

export function addReviewMembership(draft: ReviewDraft, membership: ReviewScanMembership): ReviewDraft {
  const existing = draft.memberships.find((item) => item.scan_id === membership.scan_id);
  if (existing?.role === membership.role) return draft;
  return {
    ...draft,
    memberships: existing
      ? draft.memberships.map((item) => item.scan_id === membership.scan_id ? { ...membership } : item)
      : [...draft.memberships, { ...membership }],
  };
}

type SnapshotRole = "audio" | "video";

function snapshotRoleForFilter(filter: ReviewFilter): SnapshotRole {
  return filter.source === "audio" ? "audio" : "video";
}

export function removedSnapshotKey(scanId: string, role: SnapshotRole): string {
  return `${scanId}:${role}`;
}

export function membershipHasRole(
  membership: ReviewScanMembership | undefined,
  role: SnapshotRole,
): boolean {
  return membership?.role === role || membership?.role === "both";
}

/**
 * Change one scan's membership while preserving exact role-local snapshots for the
 * current editing session. Newly requested roles with no cached snapshot are left
 * empty for the caller to populate from immutable source findings.
 */
export function changeReviewMembership(
  draft: ReviewDraft,
  membership: ReviewScanMembership | null,
  scanId = membership?.scan_id,
): ReviewDraft {
  if (!scanId) return draft;
  const existing = draft.memberships.find((item) => item.scan_id === scanId);
  let filters = draft.filters;
  let removedSnapshots = { ...draft.removedSnapshots };

  for (const role of ["audio", "video"] as const) {
    const hadRole = membershipHasRole(existing, role);
    const wantsRole = membershipHasRole(membership ?? undefined, role);
    const key = removedSnapshotKey(scanId, role);
    if (hadRole && !wantsRole) {
      const removed = filters.filter((filter) => (
        filter.source_scan_id === scanId && snapshotRoleForFilter(filter) === role
      ));
      filters = filters.filter((filter) => !(
        filter.source_scan_id === scanId && snapshotRoleForFilter(filter) === role
      ));
      if (removed.length) removedSnapshots[key] = clone(removed);
    } else if (!hadRole && wantsRole && removedSnapshots[key]) {
      filters = [...filters, ...clone(removedSnapshots[key])];
      delete removedSnapshots[key];
    }
  }

  return {
    ...draft,
    memberships: membership
      ? existing
        ? draft.memberships.map((item) => item.scan_id === scanId ? { ...membership } : item)
        : [...draft.memberships, { ...membership }]
      : draft.memberships.filter((item) => item.scan_id !== scanId),
    filters,
    removedSnapshots,
  };
}

export function removeReviewMembership(draft: ReviewDraft, scanId: string): ReviewDraft {
  return changeReviewMembership(draft, null, scanId);
}

export function restoreReviewMembership(draft: ReviewDraft, membership: ReviewScanMembership): ReviewDraft {
  return changeReviewMembership(draft, membership);
}

export function snapshotReviewFilters(draft: ReviewDraft, filters: ReviewFilter[]): ReviewDraft {
  return {
    ...draft,
    filters: [
      ...draft.filters,
      ...filters.map((filter) => ({ ...clone(filter), id: stableId() })),
    ],
  };
}

/**
 * Changes to these fields mark a community filter as edited by the user (shared as their
 * verdict), and a label change does for a language filter, whose label is its expression.
 * Turning a filter on or off is a personal choice and never counts.
 */
const COMMUNITY_EDIT_FIELDS = ["start_seconds", "end_seconds", "category", "subcategory", "severity", "edit_action"] as const;

function communityEdit(target: ReviewFilter, patch: Partial<ReviewFilter>) {
  if (COMMUNITY_EDIT_FIELDS.some((field) => field in patch && patch[field] !== target[field])) return true;
  const category = "category" in patch ? patch.category : target.category;
  return category === "language" && "label" in patch && (patch.label || null) !== (target.label || null);
}

/**
 * Apply a local filter edit. A direct change to a community filter's times, classification,
 * severity, action or, for a language filter, label (its word or phrase) marks it
 * `community_edited`. A label change marks `label_edited` immediately so the display follows
 * the relabel; restoring the loaded label restores its loaded flag (keeping the draft clean).
 * A saved filter's provenance (its source and source scan, finding or community filter) is
 * immutable on the server, so such changes are ignored, except that a manual filter (see
 * `isManualReviewFilter`) may change its source between audio and video.
 */
export function updateReviewFilter(draft: ReviewDraft, filterId: string, patch: Partial<ReviewFilter>): ReviewDraft {
  if (draft.newManualFilters.some((filter) => filter.id === filterId)) {
    return { ...draft, newManualFilters: draft.newManualFilters.map((filter) =>
      filter.id === filterId ? { ...filter, ...patch, id: filterId } : filter) };
  }
  const target = draft.filters.find((filter) => filter.id === filterId);
  patch = withoutProvenance(patch, Boolean(target && isManualReviewFilter(draft, target)));
  const pair = draft.filterBases[filterId];
  if (target?.community_source_id && communityEdit(target, patch)) {
    patch = { ...patch, community_edited: true };
  }
  if ("label" in patch && !("label_edited" in patch)) {
    const current = draft.filters.find((filter) => filter.id === filterId);
    const loaded = pair?.effective;
    if (current && patch.label !== current.label) {
      patch = { ...patch, label_edited: loaded && patch.label === loaded.label ? loaded.label_edited : true };
    }
  }
  return {
    ...draft,
    filters: draft.filters.map((filter) => filter.id === filterId ? { ...filter, ...patch, id: filter.id } : filter),
    filterBases: pair ? { ...draft.filterBases, [filterId]: {
      ...pair, base: { ...pair.base, ...patch, id: filterId },
    } } : draft.filterBases,
  };
}

const PROVENANCE_FIELDS = ["source", "source_scan_id", "source_finding_id", "community_source_id", "community_filter_id"] as const;

function withoutProvenance(patch: Partial<ReviewFilter>, sourceEditable: boolean): Partial<ReviewFilter> {
  const fields = PROVENANCE_FIELDS.filter((field) => !(sourceEditable && field === "source"));
  if (!fields.some((field) => field in patch)) return patch;
  const kept = { ...patch };
  for (const field of fields) delete kept[field];
  return kept;
}

/** Whether a filter was added by hand (unsaved, or saved in a manual scan) rather than detected or shared. */
export function isManualReviewFilter(draft: ReviewDraft, filter: Pick<ReviewFilter, "id" | "source_scan_id" | "community_source_id">): boolean {
  if (draft.newManualFilters.some((manual) => manual.id === filter.id)) return true;
  return !filter.community_source_id && Boolean(filter.source_scan_id && draft.manualScanIds.includes(filter.source_scan_id));
}

export function deleteReviewFilter(draft: ReviewDraft, filterId: string): ReviewDraft {
  return { ...draft, filters: draft.filters.filter((filter) => filter.id !== filterId),
    newManualFilters: draft.newManualFilters.filter((filter) => filter.id !== filterId) };
}

export function stageManualReviewFilter(draft: ReviewDraft, filter: NewManualReviewFilter): ReviewDraft {
  return { ...draft, newManualFilters: [...draft.newManualFilters, { ...clone(filter), id: filter.id || stableId() }] };
}

export function applyReviewRetimeResult(draft: ReviewDraft, result: ReviewRetimeResult): ReviewDraft {
  const acceptedCredits = result.accepted_credits && draft.acceptedCredits
    ? { ...clone(draft.acceptedCredits), accepted_boundary_seconds: result.accepted_credits.accepted_boundary_seconds }
    : clone(result.accepted_credits);
  const isNewCommunity = (filter: ReviewFilter) => filter.community_source_id && draft.communityDraftTokens[filter.community_source_id];
  return {
    ...applyReviewFilterResult(draft, {
      filters: [...result.filters, ...draft.filters.filter(isNewCommunity)],
      base_filters: [...(result.base_filters ?? result.filters), ...reviewDraftFilters(draft).filter(isNewCommunity)],
    }),
    synchronization: clone(result.synchronization),
    policy_owner_id: result.policy_owner_id ?? draft.policy_owner_id,
    policy_revision: result.policy_revision ?? draft.policy_revision,
    mcfDocument: clone(result.mcf_document),
    acceptedCredits,
  };
}

/** Stage an accepted credits boundary in a review draft.
 * @param draft Current editable review.
 * @param result Accepted credits result from the API.
 */
export function applyCreditsAcceptance(draft: ReviewDraft, result: CreditsAcceptanceResult): ReviewDraft {
  const previousScanId = draft.acceptedCredits?.scan_id;
  const withoutPrevious = previousScanId ? {
    ...draft,
    memberships: draft.memberships.filter((item) => item.scan_id !== previousScanId),
    filters: draft.filters.filter((filter) => filter.source_scan_id !== previousScanId),
    removedSnapshots: Object.fromEntries(
      Object.entries(draft.removedSnapshots).filter(([key]) => !key.startsWith(`${previousScanId}:`)),
    ),
  } : draft;
  const withMembership = addReviewMembership(withoutPrevious, result.membership);
  const existingIndex = withMembership.filters.findIndex((filter) => (
    filter.source_scan_id === result.filter.source_scan_id
    && filter.source_finding_id === result.filter.source_finding_id
  ));
  const [acceptedFilter] = withFilterProvenance([result.filter], withMembership.filters);
  const acceptedBase = result.base_filter ? withFilterProvenance([result.base_filter], previousBases(withMembership)) : undefined;
  return {
    ...withMembership,
    filterBases: { ...withMembership.filterBases, ...filterBases([acceptedFilter], acceptedBase) },
    policy_owner_id: result.policy_owner_id ?? draft.policy_owner_id,
    policy_revision: result.policy_revision ?? draft.policy_revision,
    acceptedCredits: clone(result.accepted_credits),
    filters: existingIndex < 0
      ? [...withMembership.filters, acceptedFilter]
      : withMembership.filters.map((filter, index) => index === existingIndex ? acceptedFilter : filter),
  };
}

export function discardReviewDraft(draft: ReviewDraft): ReviewDraft {
  return {
    ...draft,
    ...clone(draft.baselineState),
    removedSnapshots: {},
    communityDraftTokens: {},
  };
}

export function replaceReviewDraftAfterSave(draft: ReviewDraft, saved: SavedReview): ReviewDraft {
  void draft;
  return createReviewDraft(saved, saved.name);
}

export function forgetRemovedSnapshots(draft: ReviewDraft): ReviewDraft {
  return { ...draft, removedSnapshots: {} };
}

export function duplicateReviewDraft(draft: ReviewDraft, name: string): ReviewDraft {
  const duplicate = {
    ...createReviewDraft(null, name, undefined, draft.audioPaddingSeconds),
    memberships: clone(draft.memberships),
    // Community filters belong to the saved review's snapshots; a new review includes them again by link.
    filters: draft.filters.filter((filter) => !filter.community_source_id).map((filter) => ({ ...clone(filter), id: stableId() })),
    mcfDocument: clone(draft.mcfDocument),
    synchronization: clone(draft.synchronization),
    acceptedCredits: clone(draft.acceptedCredits),
    mcfMetadataSeed: null,
  };
  return duplicate;
}
