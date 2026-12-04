import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { JellyfinMediaItem } from "../api/api-media-types";
import type { EditarrItem } from "../api/api-stable-media";
import { StableItemPage } from "./stable-item-page";

const api = vi.hoisted(() => ({ fetchEditarrItem: vi.fn(), fetchLibraryItem: vi.fn(), writeUserValue: vi.fn() }));

vi.mock("../api/api-stable-media", () => ({ fetchEditarrItem: api.fetchEditarrItem, resolveLegacyItem: vi.fn() }));
vi.mock("../shared/user-storage", () => ({ writeUserValue: api.writeUserValue }));
vi.mock("../api/api-service", () => ({ fetchLibraryItem: api.fetchLibraryItem }));
vi.mock("./media-detail", () => ({
  LibraryBreadcrumbs: () => null,
  MediaDetail: ({ item, breadcrumbs }: { item: JellyfinMediaItem; breadcrumbs: { label: string }[] }) =>
    <nav aria-label={item.name}>{breadcrumbs.map((crumb) => crumb.label).join(" / ")}</nav>,
}));

const episode = (id: string, parentId: string) => ({
  id, library_id: "shows", parent_id: parentId, item_type: "Episode", name: `Episode ${id}`, season_number: 1, versions: [],
}) as unknown as JellyfinMediaItem;

describe("StableItemPage", () => {
  it("uses the route's live binding for the library and parent breadcrumbs when active_item is null", async () => {
    const identity: EditarrItem = {
      title_id: "title-1", name: "Pilot", active_item: null, active_items: [episode("e1", "season-a"), episode("e2", "season-b")],
      versions: [], selected_version_id: null, choose_version: true,
    };
    api.fetchEditarrItem.mockResolvedValue(identity);
    api.fetchLibraryItem.mockImplementation(async (id: string) => id === "season-b"
      ? { id, item_type: "Season", name: "Season 2", parent_id: "series" }
      : { id, item_type: "Series", name: "The Show", parent_id: null });
    const onLibraryChange = vi.fn();

    render(<StableItemPage route={{ kind: "title", titleId: "title-1", itemId: "e2" }}
      libraries={[{ id: "shows", name: "Shows" } as never]} onNavigate={() => true} onReplace={() => {}}
      onDirtyChange={() => {}} onUnavailable={() => {}} onLibraryChange={onLibraryChange} />);

    const crumbs = await screen.findByRole("navigation", { name: "Episode e2" });
    await waitFor(() => expect(crumbs).toHaveTextContent("Shows / The Show / Season 2 / Pilot"));
    expect(api.fetchLibraryItem).toHaveBeenCalledWith("season-b");
    expect(onLibraryChange).toHaveBeenLastCalledWith("shows");
  });

  it("remembers the route's live item rather than the title's selected version", async () => {
    api.fetchEditarrItem.mockResolvedValue({
      title_id: "title-1", name: "Pilot", active_item: episode("e1", "season-a"),
      active_items: [episode("e1", "season-a"), episode("e2", "season-b")],
      versions: [], selected_version_id: "version-e1", choose_version: true,
    } satisfies EditarrItem);
    api.fetchLibraryItem.mockResolvedValue({ id: "season-b", item_type: "Season", name: "Season 2", parent_id: null });

    render(<StableItemPage route={{ kind: "title", titleId: "title-1", itemId: "e2" }}
      libraries={[{ id: "shows", name: "Shows" } as never]} onNavigate={() => true} onReplace={() => {}}
      onDirtyChange={() => {}} onUnavailable={() => {}} />);

    await screen.findByRole("navigation", { name: "Episode e2" });
    expect(api.writeUserValue).toHaveBeenLastCalledWith("library-last-route.shows", "title/title-1/item/e2");
  });
});
