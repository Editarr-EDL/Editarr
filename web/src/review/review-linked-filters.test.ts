import { expect, it } from "vitest";

import { groupFiltersByLink, linkedSiblings } from "./review-linked-filters";

const filter = (id: string, link_id: string | null) => ({ id, link_id });

it("groups filters by shared link id and drops unlinked or lone filters", () => {
  const groups = groupFiltersByLink([
    filter("gore", "clip-1"), filter("plain", null), filter("choking", "clip-1"),
    filter("lone", "clip-2"), filter("legacy", undefined as unknown as null), filter("nudity", "clip-1"),
  ]);
  expect([...groups.keys()]).toEqual(["clip-1"]);
  expect(groups.get("clip-1")!.map((item) => item.id)).toEqual(["gore", "choking", "nudity"]);
});

it("returns each sibling outside the given members once, in review order", () => {
  const filters = [filter("gore", "clip-1"), filter("choking", "clip-1"), filter("nudity", "clip-1"),
    filter("fight", "clip-2"), filter("weapon", "clip-2"), filter("plain", null)];
  const groups = groupFiltersByLink(filters);
  expect(linkedSiblings(groups, [filters[0]]).map((item) => item.id)).toEqual(["choking", "nudity"]);
  expect(linkedSiblings(groups, [filters[0], filters[1]]).map((item) => item.id)).toEqual(["nudity"]);
  expect(linkedSiblings(groups, [filters[1], filters[3]]).map((item) => item.id)).toEqual(["gore", "nudity", "weapon"]);
  expect(linkedSiblings(groups, [filters[5]])).toEqual([]);
});

it("hides siblings once the others in the link are gone", () => {
  const remaining = [filter("gore", "clip-1")];
  expect(linkedSiblings(groupFiltersByLink(remaining), remaining)).toEqual([]);
});
