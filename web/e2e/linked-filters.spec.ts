// UI test against mocked API data, not an integrated proof: no production model double yet produces linked findings.
import { expect, test, type Page } from "@playwright/test";
import { expectNoAccessibilityViolations, expectNoHorizontalPageOverflow, json, mockApi, mockReview, type MockReviewFilter } from "./app-fixtures";
import { chooseWorkflowStep } from "./workflow-actions";

const visual = (
  id: string, category: MockReviewFilter["category"], subcategory: string, severity: MockReviewFilter["severity"],
  label: string, start: number, link_id: string | null,
): MockReviewFilter => ({
  id, source_scan_id: "scan-five", source_finding_id: null, source: "visual", category, subcategory, severity,
  mcf_channel: "video", mcf_comment: null, label, details: label, group_key: null, link_id,
  start_seconds: start, end_seconds: start + 5, confidence: 0.9, edit_action: "skip", selected: true,
});

const filters = [
  visual("gore", "violence", "gore", "high", "Bloody struggle", 600, "clip-1"),
  visual("choking", "violence", "choking", "medium", "Hands at throat", 600, "clip-1"),
  visual("shove", "violence", "violence", "low", "Shoving", 900, null),
  // Earlier rows give the filter list enough height to scroll.
  ...Array.from({ length: 12 }, (_, index) => visual(`nudity-${index}`, "nudity", "nudity", "low", `Scene ${index + 1}`, 60 + index * 20, null)),
];

/** Open a saved review of the linked filters, grouped by Category, recording each save request body. */
async function openLinkedReview(page: Page) {
  await mockApi(page);
  await page.route("**/api/mcf-registry", (route) => json(route, { families: [
    { token: "language", label: "Language", categories: [{ token: "swearing", label: "Swearing" }] },
    { token: "nudity", label: "Nudity", categories: [{ token: "nudity", label: "Nudity (General)" }] },
    { token: "violence", label: "Violence", categories: [
      { token: "violence", label: "Violence (General)" }, { token: "gore", label: "Gore" }, { token: "choking", label: "Choking" },
    ] },
  ] }));
  const review = mockReview("linked-review", "Linked review", "source-1", filters);
  const saves: Array<Record<string, unknown>> = [];
  await page.route("**/api/library-items/movie-1/reviews?*", (route) => json(route, [review]));
  await page.route("**/api/reviews/linked-review", async (route) => {
    if (route.request().method() !== "PUT") { await json(route, review); return; }
    const body = route.request().postDataJSON() as Record<string, unknown>;
    saves.push(body);
    await json(route, { ...review, revision: review.revision + saves.length });
  });
  await page.goto("/#/library/movies/item/movie-1");
  await chooseWorkflowStep(page, "Review");
  await page.getByRole("combobox", { name: "Group by" }).selectOption("category");
  const video = page.getByRole("region", { name: "Video review filters" });
  await expect(video).toBeVisible();
  return { video, saves };
}

const row = (page: Page, id: string) => page.locator(`tr[data-filter-ids="${id}"]`);

for (const width of [1440, 320]) {
  test(`${width}px linked filters name their siblings and move to them`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const { video } = await openLinkedReview(page);
    for (const name of [/^Nudity \(General\) subcategory/, /^Gore subcategory/, /^Bloody struggle finding group/,
      /^Violence \(General\) subcategory/, /^Shoving finding group/]) {
      await video.getByRole("button", { name }).click();
    }
    for (let index = 0; index < 12; index += 1) await video.getByRole("button", { name: new RegExp(`^Scene ${index + 1} finding group`) }).click();

    const links = row(page, "gore").getByRole("group", { name: "Also flagged as" });
    await expect(links).toContainText("Choking");
    await expect(links.locator(".review-chip-severity")).toHaveText("Medium");
    await expect(row(page, "shove").getByRole("group", { name: "Also flagged as" })).toHaveCount(0);
    await expect(row(page, "choking")).toHaveCount(0);
    await expect(video.getByRole("button", { name: /^Choking subcategory/ })).toHaveAttribute("aria-expanded", "false");

    await links.getByRole("button", { name: "Go to linked filter Choking, Medium severity, at 10:00" }).click();
    await expect(video.getByRole("button", { name: /^Choking subcategory/ })).toHaveAttribute("aria-expanded", "true");
    const choking = row(page, "choking");
    await expect(choking).toBeFocused();
    await expect(choking).toHaveClass(/is-link-target/);
    await expect(choking).toBeInViewport();
    const back = choking.getByRole("group", { name: "Also flagged as" });
    await expect(back).toContainText("Gore");
    await expect(back.locator(".review-chip-severity")).toHaveText("High");

    // Keyboard: Tab from the focused row past its checkbox to its link, then Enter.
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    const goreLink = back.getByRole("button", { name: "Go to linked filter Gore, High severity, at 10:00" });
    await expect(goreLink).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(row(page, "gore")).toBeFocused();
    await expect(row(page, "gore")).toHaveClass(/is-link-target/);
    await expect(row(page, "gore")).toBeInViewport();
    await expect(choking).not.toHaveClass(/is-link-target/);

    await expect.poll(() => page.getByRole("region", { name: "Filter results" })
      .evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0);
    await expectNoHorizontalPageOverflow(page);
    await expectNoAccessibilityViolations(page);
  });
}

test("saving after adding a manual filter sends no link_id", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { saves } = await openLinkedReview(page);
  await page.getByRole("button", { name: "Add Manual Filter" }).click();
  const dialog = page.getByRole("dialog", { name: "Add Manual Filter" });
  await dialog.getByLabel("Manual filter label").fill("Manual shove");
  await dialog.getByRole("button", { name: "Add Filter", exact: true }).click();
  await Promise.all([
    page.waitForRequest((request) => request.url().endsWith("/api/reviews/linked-review") && request.method() === "PUT"),
    page.getByRole("button", { name: "Save Changes" }).click(),
  ]);
  await expect.poll(() => saves.length).toBe(1);
  const manual = saves[0].new_manual_filters as Array<Record<string, unknown>>;
  expect(manual).toEqual([expect.objectContaining({ label: "Manual shove" })]);
  expect(manual[0]).not.toHaveProperty("link_id");
});
