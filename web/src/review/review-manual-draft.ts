import type { NewManualReviewFilter, ReviewFilter } from "../api/api-review-types";

type EditableFields = "category" | "subcategory" | "end_seconds";
export type ManualFilterDraft = Omit<NewManualReviewFilter, EditableFields> & Pick<ReviewFilter, EditableFields>;

export function manualDraftRows(filters: ManualFilterDraft[]): ReviewFilter[] {
  return filters.map((filter) => ({
    ...filter, source_scan_id: null, source_finding_id: null, link_id: null,
    confidence: filter.confidence ?? null, selected: filter.selected ?? true,
  }));
}

/**
 * The request body for new manual filters. `link_id` is server-owned and the server rejects unknown
 * fields, so it is dropped even if an edit patch copied it onto a draft.
 */
export function manualFilterPayload(filters: readonly NewManualReviewFilter[]): NewManualReviewFilter[] {
  return filters.map((filter) => {
    const { link_id: _linkId, ...payload } = filter as NewManualReviewFilter & { link_id?: unknown };
    return payload;
  });
}

export function validManualDraft(filter: ManualFilterDraft): filter is NewManualReviewFilter {
  return Boolean(filter.category && filter.subcategory) && Number.isFinite(filter.start_seconds)
    && filter.start_seconds >= 0 && filter.end_seconds !== null && Number.isFinite(filter.end_seconds)
    && filter.end_seconds > filter.start_seconds;
}
