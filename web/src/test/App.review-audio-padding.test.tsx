import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "../App";
import type { ReviewCreate, ReviewSave, SavedReview } from "../api/api-review-types";
import { AuthenticationGate } from "../auth/auth-gate";
import { completeScan, installProductionApi, json, reviewFilter, savedReview } from "./app-test-fixtures";
import { openReviewSources } from "./review-workflow-test-helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("previews and saves Review-wide padding using the scan's unpadded findings", async () => {
  const scan = completeScan({ id: "scan-five", scan_id: 5, name: "Language scan", scan_video: false });
  const detected = { ...reviewFilter("detected", "audio"), id: 11, scan_id: scan.id,
    start_seconds: 5.22, end_seconds: 5.58, audio_padding_eligible: true };
  const legacy = { ...reviewFilter("legacy", "audio"), id: 12, scan_id: scan.id,
    start_seconds: 20, end_seconds: 22, audio_padding_eligible: false };
  let review: SavedReview | undefined;
  const creates: ReviewCreate[] = [];
  const saves: ReviewSave[] = [];
  const drafts: unknown[] = [];
  const savedPreviews: string[] = [];
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:audio-padding-preview");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  const baseApi = installProductionApi();
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const { pathname } = new URL(String(input), "http://editarr.test");
    if (pathname === "/api/review-defaults/audio-padding") return json({ audio_padding_seconds: 0.125 });
    if (pathname === "/api/scans/history") return json([scan]);
    if (pathname === `/api/scans/${scan.id}/findings`) return json({ revision: 0, findings: [detected, legacy] });
    if (pathname === "/api/library-items/movie-1/reviews/preview") {
      drafts.push(JSON.parse(String(init?.body)));
      return new Response(new Blob(["draft clip"]));
    }
    if (pathname.endsWith("/mute-preview")) {
      savedPreviews.push(pathname);
      return new Response(new Blob(["saved clip"]));
    }
    if (pathname === "/api/library-items/movie-1/reviews") {
      if (init?.method !== "POST") return json(review ? [review] : []);
      const create = JSON.parse(String(init.body)) as ReviewCreate;
      creates.push(create);
      review = savedReview({ name: create.name, audio_padding_seconds: create.audio_padding_seconds,
        filters: create.filters ?? [], memberships: create.memberships, scans: [{ scan, role: "audio" }] });
      return json(review);
    }
    if (pathname === "/api/reviews/review-1" && review) {
      if (init?.method === "PUT") {
        const save = JSON.parse(String(init.body)) as ReviewSave;
        saves.push(save);
        review = { ...review, audio_padding_seconds: save.audio_padding_seconds, filters: save.filters,
          revision: review.revision + 1, content_revision: review.content_revision + 1 };
      }
      return json(review);
    }
    return baseApi(input, init);
  }));

  window.location.hash = "#/library/movies";
  render(<AuthenticationGate><App /></AuthenticationGate>);
  fireEvent.click(await screen.findByRole("button", { name: "Open Example Movie" }));
  fireEvent.click(await screen.findByRole("button", { name: "New Review" }));
  fireEvent.change(screen.getByLabelText("New review name"), { target: { value: "Audio timing" } });
  fireEvent.click(screen.getByRole("button", { name: "Start new review" }));
  const padding = () => screen.getByRole("spinbutton", { name: "Milliseconds per side" });
  await waitFor(() => expect(padding()).toHaveValue(125));
  fireEvent.click(within(await openReviewSources()).getByRole("checkbox", { name: /Language scan/ }));
  fireEvent.keyDown(screen.getByRole("dialog", { name: "Included scans" }), { key: "Escape" });

  expect(await screen.findByText("Review mute 00:00:05.095–00:00:05.705")).toBeVisible();
  expect(screen.getByText("Detected cue 00:00:05.220–00:00:05.580")).toBeVisible();
  expect(screen.getByText("1 eligible audio finding")).toBeVisible();
  expect(screen.getByText("0:20–0:22")).toBeVisible();
  fireEvent.change(padding(), { target: { value: "450" } });
  expect(screen.getByText("Review mute 00:00:04.770–00:00:06.030")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: /Preview Sp\*k\*n w\*rd at 0:05/ }));
  await waitFor(() => expect(drafts).toEqual([expect.objectContaining({ source_finding_id: 11,
    start_seconds: 5.22, end_seconds: 5.58, audio_padding_seconds: 0.45 })]));

  fireEvent.click(screen.getByRole("button", { name: "Save Review" }));
  await waitFor(() => expect(creates).toHaveLength(1));
  expect(creates[0]).toMatchObject({ audio_padding_seconds: 0.45,
    filters: [expect.objectContaining({ start_seconds: 5.22, end_seconds: 5.58 }), expect.anything()] });
  await screen.findByRole("button", { name: "Save Changes" });
  fireEvent.click(screen.getByRole("button", { name: /Preview Sp\*k\*n w\*rd at 0:05/ }));
  await waitFor(() => expect(savedPreviews).toHaveLength(1));

  fireEvent.change(padding(), { target: { value: "-1" } });
  expect(padding()).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByRole("button", { name: "Save Changes" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(padding()).toHaveValue(450);
  fireEvent.change(padding(), { target: { value: "0" } });
  expect(screen.getByText("Review mute 00:00:05.220–00:00:05.580")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
  await waitFor(() => expect(saves).toHaveLength(1));
  expect(saves[0]).toMatchObject({ audio_padding_seconds: 0,
    filters: [expect.objectContaining({ start_seconds: 5.22, end_seconds: 5.58 }), expect.anything()] });
});
