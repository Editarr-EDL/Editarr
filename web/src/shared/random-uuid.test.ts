import { afterEach, expect, it, vi } from "vitest";
import { randomUuid } from "./random-uuid";

afterEach(() => vi.unstubAllGlobals());

it("creates a version 4 UUID where randomUUID is unavailable outside a secure context", () => {
  vi.stubGlobal("crypto", { getRandomValues: (bytes: Uint8Array) => bytes.fill(0xff) });
  expect(randomUuid()).toBe("ffffffff-ffff-4fff-bfff-ffffffffffff");
});
