import type { ReviewFilter } from "../api/api-review-types";
import type { ReviewDraft } from "./review-draft";
import { deleteReviewFilter, updateReviewFilter } from "./review-draft";

// Read-only or derived provenance that `updateReviewFilter` maintains itself.
const DERIVED = new Set(["id", "label_edited", "community", "community_edited", "audio_padding_eligible"]);

type FilterRow = Partial<ReviewFilter> & { id: string };

function rows(draft: ReviewDraft): Map<string, FilterRow> {
  return new Map<string, FilterRow>([...draft.filters, ...draft.newManualFilters].map((filter) => [filter.id, filter]));
}

function changes(before: FilterRow, after: FilterRow): Partial<ReviewFilter> {
  const patch: Record<string, unknown> = {};
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (DERIVED.has(key)) continue;
    const value = (after as Record<string, unknown>)[key];
    if (JSON.stringify((before as Record<string, unknown>)[key]) !== JSON.stringify(value)) patch[key] = value ?? null;
  }
  return patch as Partial<ReviewFilter>;
}

/** Reapply filter edits made while a save was in flight to the draft built from its response.
 * @param sent The draft that was submitted.
 * @param current The draft as it is now, possibly edited since submitting.
 * @param fresh The clean draft created from the saved review.
 */
export function rebaseReviewDraft(sent: ReviewDraft, current: ReviewDraft, fresh: ReviewDraft): ReviewDraft {
  if (current === sent) return fresh;
  const before = rows(sent);
  const after = rows(current);
  let next = fresh;
  for (const [id, sentRow] of before) {
    const currentRow = after.get(id);
    if (!currentRow) next = deleteReviewFilter(next, id);
    else {
      const patch = changes(sentRow, currentRow);
      if (Object.keys(patch).length) next = updateReviewFilter(next, id, patch);
    }
  }
  next = withRestoredFilters(next, current, before);
  const added = current.newManualFilters.filter((filter) => !before.has(filter.id));
  return added.length ? { ...next, newManualFilters: [...next.newManualFilters, ...added] } : next;
}

/** Add saved-filter rows that reappeared during the save (such as by Undo), with their bases,
 * after the same neighbour they follow in `current`, so the next save sends them again. */
function withRestoredFilters(next: ReviewDraft, current: ReviewDraft, sent: Map<string, FilterRow>): ReviewDraft {
  const present = new Set(next.filters.map((filter) => filter.id));
  // Filters of a community link included during the save need its draft token, which the rebase drops.
  const restored = current.filters.filter((filter) => !sent.has(filter.id) && !present.has(filter.id)
    && !(filter.community_source_id && current.communityDraftTokens[filter.community_source_id]));
  if (!restored.length) return next;
  const filters = [...next.filters];
  const filterBases = { ...next.filterBases };
  current.filters.forEach((filter, index) => {
    if (!restored.includes(filter)) return;
    const previous = current.filters.slice(0, index).reverse().find((row) => filters.some((item) => item.id === row.id));
    filters.splice(previous ? filters.findIndex((item) => item.id === previous.id) + 1 : 0, 0, filter);
    const base = current.filterBases[filter.id];
    if (base) filterBases[filter.id] = base;
  });
  return { ...next, filters, filterBases };
}
