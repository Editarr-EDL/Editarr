import type { Scan } from "../api/api-scan-types";
import type { SavedReview } from "../api/api-review-types";
import { linkedSiblings } from "./review-linked-filters";
import { mergeSavedReviewFilters, type SavedReviewResult, type TieredReviewFamily, type TieredReviewResult } from "./review-results";

type Filter = SavedReview["filters"][number];

/** Join a row's own merged results into one row result spanning them all. */
function combineResults(results: SavedReviewResult[], scanById: Map<string, Scan>): SavedReviewResult {
  if (results.length === 1) return results[0];
  const filters = results.flatMap((result) => result.filters);
  return {
    key: filters.map((filter) => filter.id).join(":"),
    filters,
    startSeconds: Math.min(...results.map((result) => result.startSeconds)),
    endSeconds: Math.max(...results.map((result) => result.endSeconds)),
    descriptions: [...new Set(results.flatMap((result) => result.descriptions))],
    scanIds: [...new Set(results.flatMap((result) => result.scanIds))]
      .sort((left, right) => (scanById.get(left)?.scan_id ?? 0) - (scanById.get(right)?.scan_id ?? 0)),
  };
}

/**
 * Narrow a category row to its own filters. Linked classifications of one clip are merged into one time
 * result, but each is reviewed in its own category row, so a row drops the siblings shown in other rows and
 * takes its range, descriptions and selection from what remains. Unlinked overlapping filters stay merged.
 * @param timing Applies the section's display timing (audio padding) to a narrowed result.
 */
export function separateLinkedItem(
  item: TieredReviewResult,
  linkGroups: ReadonlyMap<string, readonly Filter[]>,
  scanById: Map<string, Scan>,
  timing: (result: SavedReviewResult) => SavedReviewResult,
): TieredReviewResult {
  const siblingIds = new Set(linkedSiblings(linkGroups, item.pathFilters).map((filter) => filter.id));
  const own = item.result.filters.filter((filter) => !siblingIds.has(filter.id));
  if (own.length === item.result.filters.length) return item;
  return {
    result: timing(combineResults(mergeSavedReviewFilters(own, scanById), scanById)),
    pathFilters: item.pathFilters,
    linked: own.some((filter) => !item.pathFilters.includes(filter)),
  };
}

/** Apply {@link separateLinkedItem} to every row of a category hierarchy. */
export function separateLinkedHierarchy(
  families: TieredReviewFamily[],
  separate: (item: TieredReviewResult) => TieredReviewResult,
): TieredReviewFamily[] {
  return families.map((family) => ({
    ...family,
    subcategories: family.subcategories.map((subcategory) => ({
      ...subcategory,
      groups: subcategory.groups.map((group) => ({ ...group, results: group.results.map(separate) })),
    })),
  }));
}
