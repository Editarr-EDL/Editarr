import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { JellyfinMediaItem } from "../api/api-media-types";
import { normalizedExportStatus } from "../review/export-status";
import { mediaItem } from "../test/app-test-fixtures";
import { MediaCard } from "./media-card";

vi.mock("../review/export-status", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../review/export-status")>();
  return { ...actual, normalizedExportStatus: vi.fn(actual.normalizedExportStatus) };
});

const item = mediaItem as JellyfinMediaItem;

test("opens its item and skips re-rendering when the parent re-renders with the same props", () => {
  const onOpen = vi.fn();
  const card = (search: string) => <div data-search={search}><MediaCard item={item} onOpen={onOpen} index={0} /></div>;
  const { rerender } = render(card("a"));
  rerender(card("ab"));
  rerender(card("abc"));

  expect(normalizedExportStatus).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "Open Example Movie" }));
  expect(onOpen).toHaveBeenCalledWith(item);
});
