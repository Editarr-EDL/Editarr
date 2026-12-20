import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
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

  const goreRow = within(section).getByRole("checkbox", { name: "Include Bloody struggle at 0:10" }).closest("tr")!;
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

const registryWith = (categories: Array<{ token: string; label: string }>) => vi.stubGlobal("fetch", vi.fn(async () => new Response(
  JSON.stringify({ families: [{ token: "violence", label: "Violence", categories }] }),
  { status: 200, headers: { "Content-Type": "application/json" } })));

/** The overview with selection applied, as the review workspace does. */
function SelectableOverview({ initial }: { initial: Filter[] }) {
  const [filters, setFilters] = useState(initial);
  return <SavedReviewOverview filters={filters} memberships={[]} scans={[]} busy={false}
    onToggleFilters={(ids, selected) => setFilters((current) => current.map((filter) => ids.includes(filter.id) ? { ...filter, selected } : filter))}
    onChangeFilter={vi.fn()} onDeleteFilter={vi.fn()} onApplyDefaults={vi.fn()} onPreviewFilter={vi.fn()} preview={null} previewDisabled />;
}

async function expandAll(section: HTMLElement) {
  for (const level of ["subcategory", "finding group"]) {
    for (const toggle of await within(section).findAllByRole("button", { name: new RegExp(` ${level}, `) })) {
      if (toggle.getAttribute("aria-expanded") === "false") fireEvent.click(toggle);
    }
  }
}

it("selects linked classifications of one clip independently in their category rows", async () => {
  registryWith([{ token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }]);
  render(<SelectableOverview initial={[
    visual("gore", "gore", "high", "Bloody struggle", 10, "clip-1"),
    visual("choking", "choking", "medium", "Hands at throat", 10, "clip-1"),
  ]} />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  await expandAll(section);
  const gore = () => within(section).getByRole("checkbox", { name: "Include Bloody struggle at 0:10" });
  const choking = () => within(section).getByRole("checkbox", { name: "Include Hands at throat at 0:10" });
  expect(within(section).queryByRole("img", { name: "Linked result repeated in another category" })).not.toBeInTheDocument();

  fireEvent.click(gore());
  expect(gore()).not.toBeChecked();
  expect(choking()).toBeChecked();
  fireEvent.click(gore());
  fireEvent.click(choking());
  expect(gore()).toBeChecked();
  expect(choking()).not.toBeChecked();
});

it("keeps unlinked overlapping filters synchronized across their category rows", async () => {
  registryWith([{ token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }]);
  render(<SelectableOverview initial={[
    visual("gore", "gore", "high", "Bloody struggle", 10, null),
    visual("choking", "choking", "medium", "Hands at throat", 12, null),
  ]} />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  await expandAll(section);
  const rows = () => within(section).getAllByRole("checkbox", { name: "Include Bloody struggle; Hands at throat at 0:10" });
  expect(rows()).toHaveLength(2);
  expect(within(section).getAllByRole("img", { name: "Linked result repeated in another category" }).length).toBeGreaterThan(0);
  fireEvent.click(rows()[0]);
  rows().forEach((checkbox) => expect(checkbox).not.toBeChecked());
});

it("times each category row of a retimed linked clip from its own filters", async () => {
  registryWith([{ token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }]);
  const withEnd = (filter: Filter, end: number): Filter => ({ ...filter, end_seconds: end });
  render(<SelectableOverview initial={[
    withEnd(visual("gore", "gore", "high", "Bloody struggle", 12, "clip-1"), 15),
    withEnd(visual("choking", "choking", "medium", "Hands at throat", 10, "clip-1"), 25),
  ]} />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  await expandAll(section);
  const gore = within(section).getByRole("checkbox", { name: "Include Bloody struggle at 0:12" }).closest("tr")!;
  const choking = within(section).getByRole("checkbox", { name: "Include Hands at throat at 0:10" }).closest("tr")!;
  expect(within(gore).getByText("0:12–0:15")).toBeVisible();
  expect(within(choking).getByText("0:10–0:25")).toBeVisible();
  expect(within(gore).getByRole("button", { name: "Go to linked filter Choking, Medium severity, at 0:10" })).toBeVisible();
});

it("shows unlinked overlapping filters with their merged range in each category row", async () => {
  registryWith([{ token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }]);
  render(<SelectableOverview initial={[
    { ...visual("gore", "gore", "high", "Bloody struggle", 12, null), end_seconds: 15 },
    { ...visual("choking", "choking", "medium", "Hands at throat", 10, null), end_seconds: 25 },
  ]} />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  await expandAll(section);
  const rows = within(section).getAllByRole("checkbox", { name: "Include Hands at throat; Bloody struggle at 0:10" });
  expect(rows).toHaveLength(2);
  rows.forEach((checkbox) => expect(within(checkbox.closest("tr")!).getByText("0:10–0:25")).toBeVisible());
});

it("keeps overlapping linked clips independent of each other", async () => {
  registryWith([{ token: "gore", label: "Gore" }, { token: "choking", label: "Choking" }]);
  const toggled = vi.fn();
  function Recording({ initial }: { initial: Filter[] }) {
    const [filters, setFilters] = useState(initial);
    return <SavedReviewOverview filters={filters} memberships={[]} scans={[]} busy={false}
      onToggleFilters={(ids, selected) => {
        toggled(ids, selected);
        setFilters((current) => current.map((filter) => ids.includes(filter.id) ? { ...filter, selected } : filter));
      }}
      onChangeFilter={vi.fn()} onDeleteFilter={vi.fn()} onApplyDefaults={vi.fn()} onPreviewFilter={vi.fn()} preview={null} previewDisabled />;
  }
  render(<Recording initial={[
    { ...visual("a-gore", "gore", "high", "A blood", 10, "clip-a"), end_seconds: 20 },
    { ...visual("a-choking", "choking", "medium", "A grip", 10, "clip-a"), end_seconds: 20 },
    { ...visual("b-gore", "gore", "medium", "B blood", 12, "clip-b"), end_seconds: 22 },
    { ...visual("b-choking", "choking", "low", "B grip", 12, "clip-b"), end_seconds: 22 },
  ]} />);
  const section = screen.getByRole("region", { name: "Video review filters" });
  await expandAll(section);
  const checkbox = (name: string) => within(section).getByRole("checkbox", { name });
  const aGore = checkbox("Include A blood at 0:10");
  expect(within(aGore.closest("tr")!).getByText("0:10–0:20")).toBeVisible();
  expect(within(checkbox("Include B blood at 0:12").closest("tr")!).getByText("0:12–0:22")).toBeVisible();
  expect(within(section).queryByRole("img", { name: "Linked result repeated in another category" })).not.toBeInTheDocument();

  fireEvent.click(aGore);
  expect(toggled).toHaveBeenLastCalledWith(["a-gore"], false);
  expect(checkbox("Include A blood at 0:10")).not.toBeChecked();
  for (const name of ["Include A grip at 0:10", "Include B blood at 0:12", "Include B grip at 0:12"]) expect(checkbox(name)).toBeChecked();
  fireEvent.click(checkbox("Include B grip at 0:12"));
  expect(toggled).toHaveBeenLastCalledWith(["b-choking"], false);
});
