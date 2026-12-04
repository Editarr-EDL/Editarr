import { useEffect, useMemo, useRef } from "react";

import { reviewDraftContentKey } from "../review-draft";
import type { useSavedReviewWorkspace } from "../review-workspace-state";

type Workspace = ReturnType<typeof useSavedReviewWorkspace>;

export const AUTOSAVE_DELAY_MS = 700;

export type AutosaveState =
  | { kind: "saved" }
  | { kind: "pending" }
  | { kind: "saving" }
  | { kind: "blocked"; message: string }
  | { kind: "conflict" }
  | { kind: "failed"; message: string };

/** Why the current draft cannot be saved yet, or null when it can. */
export function autosaveBlocker(workspace: Workspace): string | null {
  if (workspace.invalidManualFilters || workspace.invalidDraftClassification) return "Choose a category and subcategory to save this filter.";
  if (workspace.communityLoading) return "Waiting for community filters to load.";
  if (workspace.invalidAudioPadding || workspace.invalidMcfDocument || workspace.metadataSourceRequired
    || workspace.draftNameValidation?.error) return "Fix the review in the classic view to save.";
  return null;
}

/** Save the selected review shortly after each valid edit.
 * A failed attempt is not retried until the draft's content changes again. Content is
 * compared rather than draft identity, because a refused save refreshes the draft's
 * revision tokens without changing what would be sent. The content key is computed once per
 * draft object, so renders that leave the draft alone (such as the playback clock) skip it.
 */
export function useReviewAutosave(workspace: Workspace): AutosaveState {
  const { draft, busy, conflict, save, selected, error } = workspace;
  const attempted = useRef<string | null>(null);
  const saveRef = useRef(save);
  saveRef.current = save;
  const blocker = autosaveBlocker(workspace);
  const content = useMemo(() => draft ? reviewDraftContentKey(draft) : null, [draft]);
  // Equivalent to isReviewDraftDirty, reusing the cached key instead of serializing again.
  const dirty = Boolean(draft && selected && content !== draft.baseline);

  useEffect(() => {
    if (!dirty || busy || conflict || blocker || !content || attempted.current === content) return;
    const timer = window.setTimeout(() => {
      attempted.current = content;
      void saveRef.current();
    }, AUTOSAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [content, dirty, busy, conflict, blocker]);

  if (conflict) return { kind: "conflict" };
  if (busy) return { kind: "saving" };
  if (!dirty) return { kind: "saved" };
  if (blocker) return { kind: "blocked", message: blocker };
  if (attempted.current === content && error) return { kind: "failed", message: error };
  return { kind: "pending" };
}
