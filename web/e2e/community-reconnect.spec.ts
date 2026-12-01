import { expect, test } from "@playwright/test";
import type { CommunityConnection } from "../src/api/api-community";
import { expectNoAccessibilityViolations, expectNoHorizontalPageOverflow, json, mockApi } from "./app-fixtures";

for (const width of [320, 1440]) {
  test(`${width}px stages, resumes and confirms a Community reconnection`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    const identity = { installationId: "00000000-0000-4000-8000-000000000001", keyId: `sha256:${"a".repeat(64)}`, lastKnownKeyState: "active" };
    const candidate = { installationId: "00000000-0000-4000-8000-000000000002", keyId: `sha256:${"b".repeat(64)}`, stateId: null, expiresAt: 1900000000 };
    const reference = "c".repeat(64);
    const url = "https://community.test/v1/discord/start?confirmationHash=public-hash";
    let connection: CommunityConnection = { configured: true, connected: true, serviceUrl: "https://community.test", identity, profile: null, pending: null };
    let preparations = 0;
    let completions = 0;
    await page.route(/\/api\/community\/.*/, async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (request.method() !== "GET") expect(request.headers()["x-csrf-token"]).toBe("test-csrf-token");
      if (path === "/api/community/connection" && connection.identity?.keyId === identity.keyId) {
        await json(route, { code: "key_inactive", retryable: false }, 409); return;
      }
      if (path.endsWith("/reconnect/start")) {
        expect(request.postDataJSON()).toEqual({ confirmed: true });
        preparations++;
        connection = { ...connection, pendingReconnect: candidate };
        await json(route, { ...connection, authorizationUrl: url }); return;
      }
      if (path.endsWith("/reconnect/complete")) {
        expect(request.postDataJSON()).toEqual({ state_id: reference, confirmed: true });
        completions++;
        connection = { ...connection, pendingReconnect: null,
          identity: { installationId: candidate.installationId, keyId: candidate.keyId, lastKnownKeyState: "active" } };
      }
      await json(route, connection);
    });

    await page.goto("/#/settings/connections");
    const panel = page.getByRole("region", { name: "Community scans" });
    const reconnect = page.getByRole("region", { name: "Reconnect Community" });
    const prepare = reconnect.getByRole("button", { name: "Reconnect with Discord" });
    await prepare.click();
    const preparation = page.getByRole("dialog", { name: "Prepare a fresh Community connection?" });
    await expect(preparation.getByRole("button", { name: "Back" })).toBeFocused();
    await expectNoHorizontalPageOverflow(page);
    await expectNoAccessibilityViolations(page);
    expect(preparations).toBe(0);
    await preparation.getByRole("button", { name: "Prepare reconnection" }).click();
    await expect(reconnect.getByRole("link", { name: "Authorize reconnect with Discord" })).toHaveAttribute("href", url);
    await page.reload();
    await expect(reconnect.getByRole("button", { name: "Resume Discord authorization" })).toBeEnabled();
    expect(preparations).toBe(1);
    await expect(panel.getByRole("button", { name: "Disconnect community" })).toHaveCount(0);
    await expectNoHorizontalPageOverflow(page);
    await expectNoAccessibilityViolations(page);

    await reconnect.getByLabel("Discord reconnection URL or reference").fill(reference);
    await reconnect.getByRole("button", { name: "Review reconnection" }).click();
    const completion = page.getByRole("dialog", { name: "Activate this Community connection?" });
    await expect(completion).toContainText(candidate.keyId);
    await expectNoHorizontalPageOverflow(page);
    expect(completions).toBe(0);
    await completion.getByRole("button", { name: "Confirm reconnection" }).click();
    await expect(panel.getByRole("status")).toHaveText("Connected");
    expect(completions).toBe(1);
    await expect(panel.getByText(candidate.keyId)).toBeVisible();
    await expect(reconnect).toHaveCount(0);
  });
}
