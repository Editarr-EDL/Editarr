import { useEffect, useRef } from "react";

import { isReviewDraftDirty } from "../review-draft";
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
 * A failed attempt is not retried until the draft changes again.
 */
export function useReviewAutosave(workspace: Workspace): AutosaveState {
  const { draft, busy, conflict, save, selected, error } = workspace;
  const attempted = useRef<typeof draft>(null);
  const saveRef = useRef(save);
  saveRef.current = save;
  const blocker = autosaveBlocker(workspace);
  const dirty = Boolean(draft && selected && isReviewDraftDirty(draft));

  useEffect(() => {
    if (!dirty || busy || conflict || blocker || !draft || attempted.current === draft) return;
    const timer = window.setTimeout(() => {
      attempted.current = draft;
      void saveRef.current();
    }, AUTOSAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [draft, dirty, busy, conflict, blocker]);

  if (conflict) return { kind: "conflict" };
  if (busy) return { kind: "saving" };
  if (!dirty) return { kind: "saved" };
  if (blocker) return { kind: "blocked", message: blocker };
  if (attempted.current === draft && error) return { kind: "failed", message: error };
  return { kind: "pending" };
}
