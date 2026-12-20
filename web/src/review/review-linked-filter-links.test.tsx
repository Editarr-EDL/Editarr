import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { SavedReview } from "../api";
import { SavedReviewOverview } from "./review-overview";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

type Filter = SavedReview["filters"][number];
const visual = (id: string, subcategory: string, severity: Filter["severity"], details: string, start: number, link_id: string | null): Filter => ({
  id, source_scan_id: "scan-1", source_finding_id: null, source: "visual", category: "violence", subcategory, severity,
  mcf_channel: "video", mcf_comment: null, label: details, details, group_key: null, link_id,
  start_seconds: start, end_seconds: start + 5, confidence: 0.9, edit_action: "skip", selected: true,
});

it("links each classification of a flagged clip to its siblings", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ families: [{
    token: "violence", label: "Violence", categories: [
      { token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }, { token: "fighting", label: "Fighting" },
    ],
  }] }), { status: 200, headers: { "Content-Type": "application/json" } })));
  const filters = [
    visual("gore", "gore", "high", "Bloody struggle", 10, "clip-1"),
    visual("choking", "choking", "medium", "Hands at throat", 10, "clip-1"),
    visual("fight", "fighting", "low", "Shoving", 40, null),
  ];
  render(<SavedReviewOverview filters={filters} memberships={[]} scans={[]} busy={false}
    onToggleFilters={vi.fn()} onChangeFilter={vi.fn()} onDeleteFilter={vi.fn()}
    onApplyDefaults={vi.fn()} onPreviewFilter={vi.fn()} preview={null} previewDisabled />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  const open = async (name: RegExp) => fireEvent.click(await within(section).findByRole("button", { name }));
  await open(/^Gore subcategory/);
  await open(/^Bloody struggle finding group/);
  await open(/^Fighting subcategory/);
  await open(/^Shoving finding group/);

  const goreRow = within(section).getByRole("checkbox", { name: "Include Bloody struggle; Hands at throat at 0:10" }).closest("tr")!;
  const links = within(goreRow).getByRole("group", { name: "Also flagged as" });
  expect(links).toHaveTextContent("Choking");
  expect(links).toHaveTextContent("Medium");
  const fightRow = within(section).getByRole("checkbox", { name: "Include Shoving at 0:40" }).closest("tr")!;
  expect(within(fightRow).queryByRole("group", { name: "Also flagged as" })).not.toBeInTheDocument();
  expect(within(section).queryByRole("button", { name: /^Hands at throat finding group/ })).not.toBeInTheDocument();

  fireEvent.click(within(links).getByRole("button", { name: "Go to linked filter Choking, Medium severity, at 0:10" }));

  expect(within(section).getByRole("button", { name: /^Choking subcategory/ })).toHaveAttribute("aria-expanded", "true");
  expect(within(section).getByRole("button", { name: /^Hands at throat finding group/ })).toHaveAttribute("aria-expanded", "true");
  const chokingRow = section.querySelector<HTMLElement>('tr[data-filter-ids="choking"]')!;
  await waitFor(() => expect(chokingRow).toHaveFocus());
  expect(chokingRow).toHaveClass("is-link-target");
  expect(within(chokingRow).getByRole("button", { name: "Go to linked filter Gore, High severity, at 0:10" })).toBeVisible();

  fireEvent.blur(chokingRow);
  expect(chokingRow).not.toHaveClass("is-link-target");
});
