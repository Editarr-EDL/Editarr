import { useState } from "react";
import type { useSavedReviewWorkspace } from "./review-workspace-state";
import { SavedReviewOverview } from "./review-overview";
import { ManualReviewFilterDialog } from "./review-controls";
import { ExportDialog } from "./review-export-dialog";
import { ReviewDeletionDialog } from "./review-deletion-dialog";
import { canDownload, publishDestinations } from "./export-model";
import { usePrincipal } from "../auth/auth-gate";
import { ShareAction } from "../scans/sharing-dialog";
import { useReviewAccountLabel } from "./review-access";
import { ReviewSourcesMenu } from "./review-sources-menu";
import { ReviewCommunityDraftLoader } from "./review-community-draft-loader";
import { manualDraftRows } from "./review-manual-draft";
import { hasExportEvidence } from "./review-community";
import { useReviewCommunity } from "./use-review-community";
import { useReviewCommunityVotes } from "./use-review-community-votes";
import { ReviewAudioPaddingField } from "./review-audio-padding-field";
import { InteractiveReview } from "./interactive/interactive-review";
import { isAudioPaddingEligible } from "./review-audio-padding";
import {
  isReviewDraftDirty, isReviewDraftContentDirty, updateReviewFilter,
  deleteReviewFilter, discardReviewDraft, stageManualReviewFilter,
} from "./review-draft";

type Workspace = ReturnType<typeof useSavedReviewWorkspace>;

/** Edit the selected review's name, filters, scans, and exports.
 * @param workspace Review state and edit actions.
 */
export function ReviewWorkspaceEditor({ workspace, guided = false }: { workspace: Workspace; guided?: boolean }) {
  const accountLabel = useReviewAccountLabel(workspace.selected);
  const me = usePrincipal()?.userId ?? null;
  const [dialog, setDialog] = useState<"export" | "delete" | "interactive" | null>(null);
  const [invalidTiming, setInvalidTiming] = useState(false);
  const [resetTiming, setResetTiming] = useState(0);
  const community = useReviewCommunity(workspace);
  const votes = useReviewCommunityVotes(community.sources);
  const {
    scans, selected, draft, busy, preview, editingReviewName, reviewNameBeforeEdit,
    showManualFilter, preflightFocusFilterId, draftNameValidation,
    invalidDraftClassification, invalidManualFilters, invalidAudioPadding, metadataSourceRequired, invalidMcfDocument,
    availableScans, setName, setError, setDraft, setMetadataCandidates,
    setApplyStatus, setShowDuplicateReview, setEditingReviewName,
    setReviewNameBeforeEdit, setShowManualFilter, setPreflightFocusFilterId, setInvalidAudioPadding,
    renameReview, applyFilterDefaults, previewFilter, clearPreview, save, reviews, exports,
    toggleScanMembership, changeScanMembership, access, conflict,
  } = workspace;
  if (!draft) return null;
  const interactiveAvailable = Boolean(selected && me !== null && selected.owner_id === me && access.save && !selected.repair);
  const exportable = !guided && selected !== null && (publishDestinations(selected.owner_id, me, access.allowed).length > 0 || canDownload(selected.owner_id, me, access.allowed));

  const saveDisabled = busy || workspace.communityLoading || Boolean(conflict) || !access.save || invalidMcfDocument || invalidDraftClassification || invalidManualFilters || invalidTiming || invalidAudioPadding
    || metadataSourceRequired || Boolean(draftNameValidation?.error)
    || !draftNameValidation?.normalized || Boolean(selected && !isReviewDraftDirty(draft));
  const renameDisabled = busy || Boolean(conflict) || !access.rename || !draftNameValidation?.normalized || invalidTiming || invalidAudioPadding
    || Boolean(draftNameValidation.error)
    || Boolean(selected && (
      isReviewDraftContentDirty(draft)
      || draftNameValidation.normalized === selected.name
    ));
  const sources = <ReviewSourcesMenu scans={availableScans} draft={draft} entries={community.entries} maySearch={community.maySearch}
    disabled={busy || !access.field("evidence")} onToggleScan={(scan, included) => void toggleScanMembership(scan, included)}
    onChangeRole={(scan, role) => void changeScanMembership(scan, role)} onChange={setDraft}
    votesFailed={votes.loadFailed} onRetryVotes={votes.retry} />;
  const pending = community.entries.flatMap(({ included, source, link }) =>
    included && !source && link && !draft.communityDraftTokens[link.linkId] ? [link] : []);
  const duration = workspace.item.versions?.find((version) => version.id === workspace.mediaSourceId)?.duration_seconds
    ?? workspace.item.duration_seconds;

  const overview = <SavedReviewOverview
      requiredFilterIds={selected?.policy_required_filter_ids}
      lockedSeverities={selected?.policy_locked_severities}
      filters={[...draft.filters, ...manualDraftRows(draft.newManualFilters)]}
      memberships={draft.memberships}
      scans={[...(selected?.scans ?? []).map((reference) => reference.scan), ...scans]}
      audioPaddingSeconds={draft.audioPaddingSeconds}
      targetDurationSeconds={duration}
      defaultSort={guided ? "time" : "category"}
      busy={busy || Boolean(conflict)}
      filtersEditable={access.field("filters")}
      cuesEditable={access.field("cues")}
      metadataEditable={access.field("metadata") && !workspace.conflict && !selected?.repair}
      onToggleFilters={(filterIds, enabled) => setDraft((current) => current
        ? filterIds.reduce((draft, filterId) => updateReviewFilter(draft, filterId, { selected: enabled }), current)
        : current)}
      onChangeFilter={(filterId, patch) => setDraft((current) => current ? updateReviewFilter(current, filterId, patch) : current)}
      onDeleteFilter={(filterId) => setDraft((current) => current ? deleteReviewFilter(current, filterId) : current)}
      onApplyDefaults={() => void applyFilterDefaults()}
      onPreviewFilter={(filter) => void previewFilter(filter)}
      preview={preview}
      previewDisabled={!access.preview || invalidTiming || invalidAudioPadding}
      onInvalidTiming={setInvalidTiming}
      resetTiming={resetTiming}
      focusFilterId={preflightFocusFilterId}
      onFocusFilterComplete={() => setPreflightFocusFilterId(null)}
      renderFilterVote={votes.renderVote}
      sources={sources}
      stagedCommunity={pending.length > 0 && pending.map((link) => <ReviewCommunityDraftLoader
        key={`${draft.id}:${link.linkId}`} link={link} draftId={draft.id} setDraft={setDraft} />)}
    />;
  const saveControls = <div className="button-row saved-review-header-group review-save-actions">
        <button type="button" className="btn-primary compact-button" onClick={() => void save()} disabled={saveDisabled}>
          {busy ? "Saving…" : selected ? "Save Changes" : "Save Review"}
        </button>
        <button
          type="button"
          className="btn-secondary compact-button"
          onClick={() => {
            setDraft(discardReviewDraft(draft));
            setResetTiming((value) => value + 1);
            setMetadataCandidates([]);
            setApplyStatus(null);
            setEditingReviewName(false);
          }}
          disabled={busy || (!invalidTiming && !invalidAudioPadding && !isReviewDraftDirty(draft))}
        >Discard</button>
        {exportable && <button type="button" className="btn-secondary compact-button" aria-haspopup="dialog"
          disabled={busy || Boolean(conflict) || invalidAudioPadding || isReviewDraftDirty(draft)}
          title={busy ? "Wait for the current review action to finish" : invalidAudioPadding || isReviewDraftDirty(draft) ? "Save or discard review changes before exporting" : undefined}
          onClick={() => { setError(null); setDialog("export"); }}>Export</button>}
      </div>;

  return <>
    <div className="saved-review-current-header">
      <div className="saved-review-current-title">
        {editingReviewName ? <div className="saved-review-name-editor">
          <label>
            <span className="sr-only">Review name</span>
            <input
              autoFocus
              aria-label="Review name"
              value={draft.name}
              aria-invalid={Boolean(draft.name && draftNameValidation?.error)}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            />
          </label>
          <button
            type="button"
            className="btn-primary compact-button"
            onClick={() => { if (selected) void renameReview(); else setEditingReviewName(false); }}
            disabled={renameDisabled}
          >Save</button>
          <button
            type="button"
            className="btn-secondary compact-button"
            onClick={() => { setDraft({ ...draft, name: reviewNameBeforeEdit }); setEditingReviewName(false); }}
            disabled={busy}
          >Cancel</button>
        </div> : <>
          <h3>{draft.name || "Untitled review"}</h3>
          {access.rename && <button
            type="button"
            className="icon-button saved-review-rename-button"
            aria-label="Rename review"
            title="Rename review"
            onClick={() => { setReviewNameBeforeEdit(draft.name); setEditingReviewName(true); }}
            disabled={busy || Boolean(selected && isReviewDraftContentDirty(draft))}
          >✎</button>}
        </>}
      </div>
      {selected && <div className="button-row saved-review-header-group saved-review-current-actions">
        {interactiveAvailable && <button type="button" className="btn-primary compact-button"
          disabled={busy || Boolean(conflict) || !access.preview || isReviewDraftDirty(draft)}
          title={!access.preview ? "Your account cannot play review previews"
            : isReviewDraftDirty(draft) ? "Save or discard review changes first" : "Watch the video and edit filters as they play"}
          onClick={() => { setError(null); setDialog("interactive"); }}>Interactive review</button>}
        {!guided && <ShareAction source={{ kind: "review", id: selected.id }} name={selected.name}
          disabled={busy || isReviewDraftDirty(draft)} />}
        {access.duplicate && <button
          type="button"
          className="btn-secondary compact-button"
          onClick={() => { setName(""); setError(null); setShowDuplicateReview(true); }}
          disabled={busy || Boolean(conflict)}
        >Duplicate</button>}
        {access.remove && <button
          type="button"
          className="danger-button compact-button"
          aria-label="Delete review"
          onClick={() => setDialog("delete")}
          disabled={busy || Boolean(conflict)}
        >Delete Review</button>}
      </div>}
      <span className="saved-review-header-spacer" aria-hidden="true" />
      {saveControls}
    </div>
    {selected && <p className="muted-copy">Current owner: {accountLabel(selected.owner_id)}. Historical author: {accountLabel(selected.original_author_id)}. Policy source: {selected.policy_owner_id === selected.owner_id ? "current review owner" : accountLabel(selected.policy_owner_id)}, revision {selected.policy_revision}.</p>}
    {editingReviewName && draft.name && draftNameValidation?.error && <span className="form-error" role="alert">
      {draftNameValidation.error}
    </span>}
    {invalidManualFilters && <p className="form-error" role="alert">Manual filters need a category, subcategory, and an end time after the start time.</p>}
    <ReviewAudioPaddingField key={`${draft.id}:${resetTiming}`} seconds={draft.audioPaddingSeconds}
      eligibleCount={draft.filters.filter(isAudioPaddingEligible).length}
      disabled={busy || Boolean(conflict) || !access.field("timing") || Boolean(selected?.repair)}
      onInvalidChange={setInvalidAudioPadding}
      onChange={(seconds) => setDraft((current) => current && current.audioPaddingSeconds !== seconds
        ? { ...current, audioPaddingSeconds: seconds } : current)} />
    {overview}
    <div className="button-row">
      <button
        type="button"
        className="btn-secondary"
        onClick={() => { setError(null); setShowManualFilter(true); }}
        disabled={busy || !access.field("cues")}
      >Add Manual Filter</button>
    </div>
    {selected && dialog === "export" && <ExportDialog review={selected} reviews={reviews} exports={exports} allowed={access.allowed}
      exportAvailable={hasExportEvidence(selected)} onMcfIssues={workspace.setMcfPreflightIssues}
      onConflict={workspace.refreshAfterConflict} onPublished={() => void workspace.afterPublish()} onClose={() => setDialog(null)} />}
    {selected && dialog === "interactive" && <InteractiveReview workspace={workspace} onClose={() => setDialog(null)} />}
    {selected && dialog === "delete" && <ReviewDeletionDialog review={selected} onClose={() => setDialog(null)}
      onDeleted={(result) => { setDialog(null); workspace.forgetDeletedReview(result.review_id, result.retained.length, result.removed.length); }} />}
    {showManualFilter && <ManualReviewFilterDialog
      disabled={busy || Boolean(conflict) || !access.field("cues")}
      preview={preview}
      previewError={workspace.error}
      onPreview={access.preview ? (filter) => void previewFilter(filter) : undefined}
      onClose={() => { clearPreview(); setError(null); setShowManualFilter(false); }}
      onAdd={(filter) => { setDraft((current) => current ? stageManualReviewFilter(current, filter) : current); setShowManualFilter(false); }}
    />}
  </>;
}
