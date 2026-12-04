import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { SavedReview } from "../../api/api-review-types";
import * as reviews from "../../api/api-reviews";
import { AuthenticationGate } from "../../auth/auth-gate";
import { json, signedInStatus } from "../../test/app-test-fixtures";
import { useSavedReviewWorkspace } from "../review-workspace-state";
import { ReviewWorkspaceEditor } from "../review-workspace-editor";

vi.mock("../../api/api-service", () => ({ fetchMcfRegistry: vi.fn(async () => ({ families: [] })), applyFilterDefaults: vi.fn() }));
vi.mock("../../api/api-reviews", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/api-reviews")>(),
  fetchSavedReviews: vi.fn(), fetchSavedReview: vi.fn(), fetchMcfPreflight: vi.fn(), fetchExportStatus: vi.fn(),
}));
vi.mock("../../api/api-review-playback", () => ({
  startReviewPlayback: vi.fn(() => new Promise(() => {})), stopReviewPlayback: vi.fn(async () => {}),
  reportReviewPlayback: vi.fn(async () => {}), reviewPlaybackUrl: vi.fn(() => ""),
}));

const detail = {
  id: "review-1", name: "Owned review", revision: 2, content_revision: 1, edl_content_revision: 1, mcf_content_revision: 1,
  owner_id: 4, original_author_id: 4, policy_owner_id: 4, policy_revision: 1,
  memberships: [], filters: [], scans: [], accepted_credits: null,
  synchronization: { start_seconds: 0, end_seconds: 100, end_mode: "file_end" },
  mcf_document: {
    title: "Owned review", year: null, work_type: "movie", season: null, episode: null, source_url: null, imdb_url: null,
    release: null, comment: null, material_start_seconds: 0, material_end_seconds: 100,
  },
  exports: { exports: {} },
} as unknown as SavedReview;
const props = { item: { id: "media-1", name: "Movie", duration_seconds: 100 }, mediaSourceId: null, scans: [], onImported: vi.fn() };

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  vi.stubGlobal("fetch", vi.fn(async () => json(signedInStatus({ userId: 4, role: "user", capabilities: ["reviews.save.own", "reviews.preview.own"] }))));
  vi.mocked(reviews.fetchSavedReviews).mockResolvedValue([detail]);
  vi.mocked(reviews.fetchSavedReview).mockResolvedValue(detail);
  vi.mocked(reviews.fetchMcfPreflight).mockResolvedValue({ eligible: true, issues: [] } as never);
  vi.mocked(reviews.fetchExportStatus).mockResolvedValue({ exports: {}, publications: [] } as never);
});
afterEach(() => { cleanup(); vi.resetAllMocks(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("moves focus into the interactive view, keeps Tab inside, and restores focus on close", async () => {
  function Workspace() { return <ReviewWorkspaceEditor workspace={useSavedReviewWorkspace(props as never)} />; }
  render(<AuthenticationGate><Workspace /></AuthenticationGate>);
  const launch = await screen.findByRole("button", { name: "Interactive review" });
  launch.focus();
  fireEvent.click(launch);
  const view = screen.getByRole("dialog", { name: "Interactive review" });
  await waitFor(() => expect(view).toHaveFocus());

  // Playback shortcuts still reach the view, and Escape outside the editor does not close it.
  expect(fireEvent.keyDown(view, { key: " " })).toBe(false);
  fireEvent.keyDown(view, { key: "Escape" });
  expect(view).toBeInTheDocument();

  const close = screen.getByRole("button", { name: "Close" });
  fireEvent.keyDown(view, { key: "Tab" });
  expect(view).toContainElement(document.activeElement as HTMLElement);
  close.focus();
  fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
  expect(view).toContainElement(document.activeElement as HTMLElement);
  expect(launch).not.toHaveFocus();

  fireEvent.click(close);
  expect(screen.queryByRole("dialog", { name: "Interactive review" })).not.toBeInTheDocument();
  expect(launch).toHaveFocus();
});
