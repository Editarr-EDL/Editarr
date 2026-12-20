/** A scan finding or review filter that may share a `link_id` with other classifications of the same clip. */
export interface LinkableFilter {
  id: string | number;
  link_id?: string | null;
}

/**
 * Group filters by `link_id`, keeping review order within each group. Unlinked filters and links
 * with a single remaining member (for example after its siblings were deleted) are omitted.
 */
export function groupFiltersByLink<T extends LinkableFilter>(filters: readonly T[]): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const filter of filters) {
    if (!filter.link_id) continue;
    const group = groups.get(filter.link_id);
    if (group) group.push(filter);
    else groups.set(filter.link_id, [filter]);
  }
  for (const [linkId, group] of groups) if (group.length < 2) groups.delete(linkId);
  return groups;
}

/**
 * Return the linked siblings of `members`: every other filter in their link groups that is not
 * itself one of `members`, once each, in review order.
 * @param groups Link groups from {@link groupFiltersByLink} for the whole review.
 * @param members The filters shown together, such as one result row.
 */
export function linkedSiblings<T extends LinkableFilter>(groups: ReadonlyMap<string, readonly T[]>, members: readonly T[]): T[] {
  const memberIds = new Set(members.map((member) => member.id));
  const siblings = new Map<T["id"], T>();
  for (const linkId of new Set(members.map((member) => member.link_id))) {
    for (const filter of (linkId && groups.get(linkId)) || []) {
      if (!memberIds.has(filter.id)) siblings.set(filter.id, filter);
    }
  }
  return [...siblings.values()];
}
