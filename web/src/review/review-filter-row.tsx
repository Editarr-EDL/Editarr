import { Fragment, type ReactNode } from "react";
import type { McfRegistry } from "../api/api-mcf-types";
import type { Scan } from "../api/api-scan-types";
import type { SavedReview } from "../api/api-review-types";
import { formatTime } from "../shared/display";
import { MoreMenu } from "../ui/MoreMenu";
import { CommunityFilterFlags, CommunityFilterSource } from "./review-community-badges";
import { isCommunityFilter } from "./review-community";
import { previewsAudio } from "./review-preview";
import { ReviewFilterEditor } from "./review-filter-editor";
import { ReviewLinkedFilters } from "./review-linked-filter-links";
import { linkedSiblings } from "./review-linked-filters";
import { CensoredAudioWord, censorAudioWord, filterSourceOrigin, savedReviewFilterDescription, severityText, type TieredReviewResult } from "./review-results";
import { ReviewScanInfo, reviewScanSourceLabel } from "./review-scan-source";
import { formatReviewTimestamp } from "./review-timestamps";

type Filter = SavedReview["filters"][number];

/** What every filter row of a review shares: scans, policy, permissions, preview and the edit callbacks. */
export interface ReviewFilterRowContext {
  scanById: Map<string, Scan>;
  requiredIds: Set<string>;
  lockedSeverities: NonNullable<SavedReview["policy_locked_severities"]>;
  busy: boolean;
  filtersEditable: boolean;
  cuesEditable: boolean;
  metadataEditable: boolean;
  previewDisabled: boolean;
  preview: { filterId: string; url: string } | null;
  /** Show the category name in place of a missing description (the time-sorted list has no category headers). */
  categoryFallback: boolean;
  editingFilterId: string | null;
  editFilter: (filter: Filter) => void;
  finishEditing: (filter: Filter) => void;
  onInvalidTiming?: (invalid: boolean) => void;
  resetTiming?: number;
  onToggleFilters: (filterIds: string[], selected: boolean) => void;
  onChangeFilter: (filterId: string, patch: Partial<Filter>) => void;
  onDeleteFilter: (filterId: string) => void;
  onPreviewFilter: (filter: Filter) => void;
  renderFilterVote?: (filter: Filter, name: string) => ReactNode;
  registry: McfRegistry | null;
  /** The review's filters grouped by shared `link_id` (other classifications of the same clip). */
  linkGroups: ReadonlyMap<string, readonly Filter[]>;
  /** Reveal, focus and highlight the row holding a linked filter. */
  goToFilter: (filter: Filter) => void;
  highlightedFilterId: string | null;
  onHighlightEnd: () => void;
}

const severityLevels = ["high", "medium", "low"] as const;

/**
 * One review result as a row of Use | Filter | Actions. The Filter cell's first line holds the time range,
 * description, severity and action chips; its muted second line the source, community confidence,
 * contributors and flags. Each filter's actions stay on one line: Preview, its vote (community filters) and a
 * "⋯" menu with Edit and Delete. An open editor follows in its own row.
 */
export function ReviewFilterRow({ item, source, categoryName, context }: {
  item: TieredReviewResult; source: "audio" | "visual"; categoryName: string; context: ReviewFilterRowContext;
}) {
  const {
    scanById, requiredIds, lockedSeverities, busy, filtersEditable, cuesEditable, metadataEditable, previewDisabled,
    preview, categoryFallback, editingFilterId, editFilter, finishEditing, onInvalidTiming, resetTiming,
    onToggleFilters, onChangeFilter, onDeleteFilter,
    onPreviewFilter, renderFilterVote, registry, linkGroups, goToFilter, highlightedFilterId, onHighlightEnd,
  } = context;
  const result = item.result;
  // Linked classifications of one clip share its time range, so the merged result holds them all; each
  // category row reviews only its own, while other overlapping filters stay synchronized across rows.
  const siblings = linkedSiblings(linkGroups, item.pathFilters);
  const siblingIds = new Set(siblings.map((filter) => filter.id));
  const rowFilters = siblingIds.size ? result.filters.filter((filter) => !siblingIds.has(filter.id)) : result.filters;
  const descriptions = siblingIds.size ? [...new Set(rowFilters
    .map((filter) => savedReviewFilterDescription(filter, filterSourceOrigin(filter, scanById))).filter(Boolean))] : result.descriptions;
  const time = formatTime(result.startSeconds);
  const sourceScans = result.scanIds.map((id) => scanById.get(id)).filter((scan): scan is Scan => !!scan);
  const rowSelected = rowFilters.every((filter) => filter.selected);
  const rowMixed = !rowSelected && rowFilters.some((filter) => filter.selected);
  const editingFilter = item.pathFilters.find((filter) => filter.id === editingFilterId);
  const rowName = descriptions.join("; ") || categoryName;
  const descriptionFilters = new Map<string, Filter>();
  for (const filter of rowFilters) {
    const description = savedReviewFilterDescription(filter, filterSourceOrigin(filter, scanById));
    if (!descriptionFilters.has(description)) descriptionFilters.set(description, filter);
  }
  const filterName = (filter: Filter) => {
    const description = savedReviewFilterDescription(filter, filterSourceOrigin(filter, scanById)) || categoryName;
    return `${source === "audio" ? censorAudioWord(description) : description} at ${formatTime(filter.start_seconds)}`;
  };
  const severity = severityLevels.find((level) => item.pathFilters.some((filter) => filter.severity === level)) ?? "none";
  const editActions = [...new Set(rowFilters.map((filter) => filter.edit_action))];
  const reviewRangeLabel = editActions.length === 1 ? `Review ${editActions[0]}` : "Review range";
  const timestampRange = (start: number, end: number) => `${formatReviewTimestamp(start, 3)}–${formatReviewTimestamp(end, 3)}`;
  const showScanSource = sourceScans.length > 0 || !rowFilters.some(isCommunityFilter);
  const manualDraft = rowFilters.some((filter) => !filter.source_scan_id && !isCommunityFilter(filter));
  const linkedIndicator = item.linked && rowFilters.some((filter) => !item.pathFilters.includes(filter)) && <span className="linked-result-indicator" role="img" aria-label="Linked result repeated in another category"> 🔗</span>;
  const word = (description: string) => <>“<CensoredAudioWord word={description} context={descriptionFilters.get(description)?.details} />”</>;
  const previewed = preview && rowFilters.find((filter) => filter.id === preview.filterId);
  const highlighted = item.pathFilters.some((filter) => filter.id === highlightedFilterId);

  return <Fragment>
    <tr className={`review-filter-row${rowSelected || rowMixed ? "" : " is-off"}${highlighted ? " is-link-target" : ""}`}
      data-filter-ids={item.pathFilters.map((filter) => filter.id).join(" ")} tabIndex={highlighted ? -1 : undefined}
      onBlur={highlighted ? (event) => { if (!event.currentTarget.contains(event.relatedTarget)) onHighlightEnd(); } : undefined}>
      <td className="review-filter-use"><input type="checkbox" aria-label={`Include ${rowName} at ${time}`}
        aria-checked={rowMixed ? "mixed" : rowSelected} ref={(node) => { if (node) node.indeterminate = rowMixed; }}
        checked={rowSelected} disabled={busy || !filtersEditable || rowFilters.every((filter) => requiredIds.has(filter.id))}
        onChange={() => onToggleFilters(rowFilters.filter((filter) => !requiredIds.has(filter.id)).map((filter) => filter.id), !rowSelected)} /></td>
      <td className="review-filter-main">
        <div className="review-filter-line">
          {result.detectedAudioRange
            ? <span className="review-filter-time review-filter-padded-time">{reviewRangeLabel} {timestampRange(result.startSeconds, result.endSeconds)}</span>
            : <span className="review-filter-time">{time}–{formatTime(result.endSeconds)}</span>}
          {descriptions.length ? <span className="merged-descriptions">{descriptions.map((description) => <span className="merged-description-item" key={description}>
            {source === "audio" ? word(description) : description}{linkedIndicator}</span>)}</span>
            : (categoryFallback || linkedIndicator) && <span className="merged-description-fallback">{categoryFallback && categoryName}{linkedIndicator}</span>}
          <span className={`review-chip review-chip-severity severity-${severity}`}>{severityText(item.pathFilters)}</span>
          {editActions.map((action) => <span className="review-chip review-chip-action" key={action}>{action}</span>)}
          {item.pathFilters.some((filter) => lockedSeverities[filter.id]) && <small>Locked by instance policy</small>}
        </div>
        <div className="review-filter-meta">
          {result.detectedAudioRange && <span className="review-filter-detected-time">
            {result.detectedAudioRange.multiple ? "Detected cues" : "Detected cue"} {timestampRange(result.detectedAudioRange.start, result.detectedAudioRange.end)}
          </span>}
          {manualDraft && <span className="review-scan-source">Manual</span>}
          {showScanSource && (!manualDraft || sourceScans.length > 0) && <span className="review-scan-source">
            {sourceScans.length ? `Scan · ${reviewScanSourceLabel(sourceScans)}` : reviewScanSourceLabel(sourceScans)}
            <ReviewScanInfo scans={sourceScans} /></span>}
          <CommunityFilterSource filters={rowFilters} />
          <CommunityFilterFlags filters={rowFilters} />
          {rowFilters.some((filter) => requiredIds.has(filter.id)) && <small>Required by instance policy</small>}
        </div>
        <ReviewLinkedFilters siblings={siblings} registry={registry} onGoTo={goToFilter} />
        {preview && previewed && (previewsAudio(previewed)
          ? <audio aria-label={`Mute preview for ${rowName} at ${time}`} controls src={preview.url}>Your browser does not support audio previews.</audio>
          : <video aria-label={`Video preview for ${rowName} at ${time}`} controls src={preview.url}>Your browser does not support video previews.</video>)}
      </td>
      <td className="review-filter-actions-cell">{rowFilters.map((filter) => <div className="review-filter-row-actions" key={filter.id}>
        <button type="button" className="btn-secondary compact-button" aria-label={`Preview ${filterName(filter)}`}
          onClick={() => onPreviewFilter(filter)} disabled={busy || previewDisabled}><span aria-hidden="true">▶ </span>Preview</button>
        {renderFilterVote && isCommunityFilter(filter) && renderFilterVote(filter, filterName(filter))}
        <MoreMenu label={`More actions for ${filterName(filter)}`} items={[
          { key: "edit", label: "Edit", accessibleName: `Edit ${filterName(filter)}`,
            disabled: busy, onSelect: () => editFilter(filter) },
          { key: "delete", label: "Delete", accessibleName: `Delete ${filterName(filter)}`, danger: true,
            disabled: busy || !cuesEditable || requiredIds.has(filter.id),
            onSelect: () => onDeleteFilter(filter.id) },
        ]} />
      </div>)}</td>
    </tr>
    {editingFilter && <tr className="saved-review-filter-editor-row"><td colSpan={3}><fieldset className="review-fieldset" disabled={busy}>
      <ReviewFilterEditor key={editingFilter.id} filter={editingFilter} severityLocked={Boolean(lockedSeverities[editingFilter.id])}
        cuesEditable={cuesEditable} metadataEditable={metadataEditable} onInvalidTiming={onInvalidTiming} resetTiming={resetTiming}
        onChange={(patch) => onChangeFilter(editingFilter.id, patch)} onDone={() => finishEditing(editingFilter)} />
    </fieldset></td></tr>}
  </Fragment>;
}
