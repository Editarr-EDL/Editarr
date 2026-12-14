import { useEffect, useState } from "react";

import { fetchLibraryItem } from "../api/api-service";
import type { JellyfinMediaItem } from "../api/api-media-types";
import { libraryRootRoute as libraryRoute } from "../routes";
import type { Breadcrumb } from "./library-breadcrumbs";

export { libraryRoute };
export const seriesRoute = (libraryId: string, seriesId: string) =>
  `${libraryRoute(libraryId)}/series/${encodeURIComponent(seriesId)}`;
export const seasonRoute = (libraryId: string, seriesId: string, seasonId: string) =>
  `${seriesRoute(libraryId, seriesId)}/season/${encodeURIComponent(seasonId)}`;

/**
 * Series and season breadcrumbs between the library and an episode, found through the episode's Jellyfin
 * parents. Returns no crumbs for other items, while loading, or when a parent can't be loaded.
 * @param item The item shown on the page; only episodes have parent crumbs.
 * @param libraryId The library the crumbs link into.
 */
export function useEpisodeParentCrumbs(item: JellyfinMediaItem | null | undefined, libraryId: string | undefined): Breadcrumb[] {
  const parentId = item?.item_type === "Episode" ? item.parent_id : null;
  const [loaded, setLoaded] = useState<{ key: string; crumbs: Breadcrumb[] }>();
  const key = `${libraryId}:${parentId}`;
  useEffect(() => {
    if (!parentId || !libraryId) return;
    let active = true;
    void (async () => {
      const parent = await fetchLibraryItem(parentId);
      if (parent.item_type === "Series") {
        return [{ label: parent.name, route: seriesRoute(libraryId, parent.id) }];
      }
      if (parent.item_type !== "Season" || !parent.parent_id) return [];
      const series = await fetchLibraryItem(parent.parent_id);
      return [
        { label: series.name, route: seriesRoute(libraryId, series.id) },
        { label: parent.name, route: seasonRoute(libraryId, series.id, parent.id) },
      ];
    })().then((crumbs) => { if (active) setLoaded({ key, crumbs }); }, () => { if (active) setLoaded({ key, crumbs: [] }); });
    return () => { active = false; };
  }, [key, libraryId, parentId]);
  return parentId && libraryId && loaded?.key === key ? loaded.crumbs : [];
}
