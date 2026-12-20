import type { McfRegistry } from "../api/api-mcf-types";
import type { SavedReview } from "../api/api-review-types";
import { formatTime } from "../shared/display";
import { categoryLabel, familyLabel } from "./review-mcf";
import { severityText } from "./review-results";

type Filter = SavedReview["filters"][number];

/** Display name of a linked filter's classification: its subcategory, else its family. */
export function linkedFilterName(registry: McfRegistry | null, filter: Filter): string {
  return filter.subcategory ? categoryLabel(registry, filter.subcategory) : familyLabel(registry, filter.category);
}

/**
 * "Also flagged as" links from a result row to the other classifications of the same flagged clip.
 * Each link names the sibling's subcategory and severity; activating it calls `onGoTo` with the sibling.
 * Renders nothing when the row has no siblings.
 */
export function ReviewLinkedFilters({ siblings, registry, onGoTo }: {
  siblings: readonly Filter[];
  registry: McfRegistry | null;
  onGoTo: (filter: Filter) => void;
}) {
  if (!siblings.length) return null;
  return <div className="review-linked-filters" role="group" aria-label="Also flagged as">
    <span className="review-linked-filters-label" aria-hidden="true">Also flagged as</span>
    {siblings.map((sibling) => {
      const name = linkedFilterName(registry, sibling);
      const severity = severityText([sibling]);
      return <button type="button" className="review-linked-filter" key={sibling.id}
        aria-label={`Go to linked filter ${name}, ${severity} severity, at ${formatTime(sibling.start_seconds)}`}
        onClick={() => onGoTo(sibling)}>
        <span className="review-linked-filter-name">{name}</span>
        <span className={`review-chip review-chip-severity severity-${sibling.severity ?? "none"}`}>{severity}</span>
      </button>;
    })}
  </div>;
}
