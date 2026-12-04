import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import App from "../App";
import type { JellyfinMediaItem } from "../api/api-media-types";
import type { EditarrItem } from "../api/api-stable-media";
import { AuthenticationGate } from "../auth/auth-gate";
import { installProductionApi, json, mediaItem } from "./app-test-fixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const showItem = (overrides: Partial<JellyfinMediaItem>): JellyfinMediaItem => ({
  ...mediaItem, library_id: "shows", year: null, versions: [], media_source_count: 0, ...overrides,
} as JellyfinMediaItem);
const series = showItem({ id: "series-1", item_type: "Series", name: "The Show" });
const season = showItem({ id: "season-1", parent_id: "series-1", item_type: "Season", name: "Season 1", index_number: 1 });
const episode = showItem({ id: "episode-1", parent_id: "season-1", item_type: "Episode", name: "Pilot", season_number: 1, index_number: 1 });
const movie = mediaItem as JellyfinMediaItem;

const identity = (titleId: string, item: JellyfinMediaItem): EditarrItem => ({
  title_id: titleId, name: item.name, active_item: item, active_items: [item],
  selected_version_id: null, choose_version: false, current_versions: [], versions: [],
});
const titles: Record<string, EditarrItem> = {
  "title-series": identity("title-series", series),
  "title-episode": identity("title-episode", episode),
  "title-movie": identity("title-movie", movie),
};
const legacy: Record<string, string> = { "series-1": "title-series", "episode-1": "title-episode", "movie-1": "title-movie" };
const items: Record<string, JellyfinMediaItem> = { "series-1": series, "season-1": season, "episode-1": episode };

function installShows() {
  const base = installProductionApi();
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(String(input), "http://editarr.test");
    const path = url.pathname;
    if (path === "/api/libraries") return json([
      { id: "movies", name: "Movies", collection_type: "movies", locations: [] },
      { id: "shows", name: "Shows", collection_type: "tvshows", locations: [] },
    ]);
    if (path === "/api/libraries/shows/items") return json({ items: [series], total_count: 1, rating_values: [], resolution_values: [] });
    const legacyMatch = /^\/api\/editarr-items\/legacy\/([^/]+)$/.exec(path);
    if (legacyMatch) return json(titles[legacy[legacyMatch[1]]]);
    const titleMatch = /^\/api\/editarr-items\/([^/]+)$/.exec(path);
    if (titleMatch && titles[titleMatch[1]]) return json(titles[titleMatch[1]]);
    if (path === "/api/library-items/series-1/seasons") return json([season]);
    if (path === "/api/library-items/season-1/children") return json([episode]);
    if (/^\/api\/library-items\/[^/]+\/(scans|reviews)$/.test(path)) return json([]);
    const itemMatch = /^\/api\/library-items\/([^/]+)$/.exec(path);
    if (itemMatch && items[itemMatch[1]]) return json(items[itemMatch[1]]);
    return base(input, init);
  }));
}

const breadcrumbs = () => screen.getByRole("navigation", { name: "Breadcrumb" });
const sidebarLibrary = (name: string) =>
  within(screen.getByRole("navigation", { name: "Primary navigation" })).getByRole("button", { name });

it("shows Library › Series › Season › Episode on an episode page and links each ancestor", async () => {
  installShows();
  window.location.hash = "#/library/shows/series/series-1/season/season-1/item/episode-1";
  render(<AuthenticationGate><App /></AuthenticationGate>);

  await waitFor(() => expect(window.location.hash).toBe("#title/title-episode"));
  const crumbs = await waitFor(() => {
    const nav = breadcrumbs();
    within(nav).getByRole("button", { name: "Season 1" });
    return nav;
  });
  expect(within(crumbs).getAllByRole("listitem").filter((entry) => !entry.getAttribute("aria-hidden")).map((entry) => entry.textContent))
    .toEqual(["Shows", "The Show", "Season 1", "Pilot"]);
  expect(within(crumbs).getByText("Pilot")).toHaveAttribute("aria-current", "page");

  fireEvent.click(within(crumbs).getByRole("button", { name: "Season 1" }));
  await waitFor(() => expect(window.location.hash).toBe("#library/shows/series/series-1/season/season-1"));
  await screen.findByRole("heading", { name: "Season 1" });
  expect(within(breadcrumbs()).getByText("Season 1")).toHaveAttribute("aria-current", "page");
  expect(within(breadcrumbs()).getByRole("button", { name: "Shows" })).toBeInTheDocument();

  fireEvent.click(within(breadcrumbs()).getByRole("button", { name: "The Show" }));
  await screen.findByRole("heading", { name: "The Show" });
  const seriesCrumbs = breadcrumbs();
  expect(within(seriesCrumbs).getByText("The Show")).toHaveAttribute("aria-current", "page");
  expect(within(seriesCrumbs).queryByText("Season 1")).not.toBeInTheDocument();

  fireEvent.click(within(seriesCrumbs).getByRole("button", { name: "Shows" }));
  await waitFor(() => expect(window.location.hash).toBe("#library/shows"));
});

it("keeps movie pages at Library › Movie", async () => {
  installShows();
  window.location.hash = "#/library/movies/item/movie-1";
  render(<AuthenticationGate><App /></AuthenticationGate>);

  await waitFor(() => expect(window.location.hash).toBe("#title/title-movie"));
  const crumbs = await waitFor(() => {
    const nav = breadcrumbs();
    within(nav).getByText("Example Movie");
    return nav;
  });
  expect(within(crumbs).getAllByRole("button").map((button) => button.textContent)).toEqual(["Movies"]);
});

it("opens the current library's root but restores another library's remembered item", async () => {
  installShows();
  window.location.hash = "#/library/movies/item/movie-1";
  render(<AuthenticationGate><App /></AuthenticationGate>);
  await waitFor(() => expect(window.location.hash).toBe("#title/title-movie"));
  await waitFor(() => expect(sidebarLibrary("Movies")).toHaveAttribute("aria-current", "page"));

  window.location.hash = "#/library/shows/series/series-1/season/season-1/item/episode-1";
  await waitFor(() => expect(window.location.hash).toBe("#title/title-episode"));
  await waitFor(() => expect(sidebarLibrary("Shows")).toHaveAttribute("aria-current", "page"));
  expect(sidebarLibrary("Movies")).not.toHaveAttribute("aria-current");

  fireEvent.click(sidebarLibrary("Movies"));
  await waitFor(() => expect(window.location.hash).toBe("#title/title-movie"));
  await waitFor(() => expect(sidebarLibrary("Movies")).toHaveAttribute("aria-current", "page"));

  fireEvent.click(sidebarLibrary("Movies"));
  await waitFor(() => expect(window.location.hash).toBe("#library/movies"));
  expect(sidebarLibrary("Movies")).toHaveAttribute("aria-current", "page");

  fireEvent.click(sidebarLibrary("Shows"));
  await waitFor(() => expect(window.location.hash).toBe("#title/title-episode"));
  await waitFor(() => expect(sidebarLibrary("Shows")).toHaveAttribute("aria-current", "page"));

  fireEvent.click(sidebarLibrary("Shows"));
  await waitFor(() => expect(window.location.hash).toBe("#library/shows"));

  fireEvent.click(sidebarLibrary("Movies"));
  await waitFor(() => expect(window.location.hash).toBe("#library/movies"));
});
