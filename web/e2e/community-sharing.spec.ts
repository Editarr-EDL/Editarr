import { chooseWorkflowStep } from "./workflow-actions";
import { expect, test } from "@playwright/test";
import { expectNoAccessibilityViolations, expectNoHorizontalPageOverflow, json, mockApi, mockReview } from "./app-fixtures";
import { pendingPublication, planesTmdbUrl, sharingContextFixture, sharingPreviewFixture, submissionPreviewFixture } from "../src/scans/sharing-test-fixtures";
import type { PublicationJob, SharingContext, SharingDraft, SubmissionWork } from "../src/api/api-sharing";
import type { Locator, Page } from "@playwright/test";

/** Serve master-set routes the page uses on load; registered after the community catch-all so they take priority. */
async function mockAliases(page: Page) {
  await page.route("**/api/community/aliases", (route) => json(route, { version: 1, choices: [
    { kind: "alias", aliasId: "theatrical", label: "Theatrical" }, { kind: "other", label: "Other" }] }));
  await page.route("**/api/community/sync/run", (route) => json(route, { version: 1, ran: false, state: "idle", lastRunAt: null,
    nextDueAt: null, lastError: null, unreadCount: 0, notifications: [] }));
  await page.route("**/api/community/masters?*", (route) => json(route, { version: 1, links: [] }));
}
const chooseVersion = (dialog: Locator) => dialog.getByLabel("Which version is this?").selectOption("theatrical");

const completedScan = {
  id: "scan-previous", scan_id: 7, media_item_id: "media-1", library_id: "movies", jellyfin_item_id: "movie-1",
  item_name: "Example Movie", item_type: "Movie", media_source_id: "source-1", media_source_name: "4K HDR",
  name: "Audio test scan", origin: "generated", status: "complete", scan_audio: true, audio_model: "whisper",
  scan_video: false, video_model: null, frame_interval: 1, speed_up: false, error_message: null,
  created_at: "2026-08-19T00:00:00Z", updated_at: "2026-08-19T00:00:00Z",
};

type MediaIdentity = NonNullable<SharingContext["mediaIdentity"]>;

async function mockLibraryAssociation(page: Page, identity: MediaIdentity, work: SubmissionWork) {
  const posts: { path: string; draft: SharingDraft }[] = [];
  await page.route(/\/api\/community\/(sharing|publications)\//, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "DELETE") return json(route, { discarded: true });
    if (request.method() === "GET") return json(route, {
      ...sharingContextFixture(), mediaIdentity: identity, mediaIdentitySource: "jellyfin",
    });
    const draft = request.postDataJSON() as SharingDraft;
    posts.push({ path, draft });
    if (!path.endsWith("/preview")) return json(route, { code: "unexpected_publication" }, 409);
    const fixture = submissionPreviewFixture();
    const publicWork = draft.media?.entity_type === "movie" && draft.media.provider === "tmdb"
      ? { ...work, tmdb: draft.media.reference, tvdb: null }
      : work;
    return json(route, {
      ...fixture, previewId: `auto-id-preview-${posts.length}`, work: publicWork,
      preview: { ...fixture.preview, artifact: { ...fixture.preview.artifact, work: publicWork } },
    });
  });
  return posts;
}

const movieWork: SubmissionWork = {
  kind: "movie", tmdb: "2609", tvdb: "4182", title: "Planes, Trains and Automobiles", year: 1987,
  season: null, episode: null, lastEpisode: null,
};

function libraryIdentity(work: SubmissionWork): MediaIdentity {
  const movie = work.kind === "movie";
  const identifiers = (["tmdb", "tvdb"] as const).flatMap((provider) => work[provider] === null ? [] : [{
    provider, entity_type: movie ? "movie" as const : "series" as const, value: work[provider],
    provenance: movie ? "jellyfin.item" : "jellyfin.series",
  }]);
  return {
    entity_type: work.kind, identifiers: movie ? identifiers : [], series_identifiers: movie ? [] : identifiers,
    episode_numbers: work.episode !== null ? [{ scheme: "aired", season: work.season, number: work.episode }] : [],
    episode_span: [], input_requirement: null, release: sharingContextFixture().mediaIdentity!.release,
  };
}

for (const width of [320, 1440]) {
  test(`${width}px auto-fills both film IDs and previews a manual override without publishing`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    await page.route("**/api/scans/history", (route) => json(route, [completedScan]));
    const posts = await mockLibraryAssociation(page, libraryIdentity(movieWork), movieWork);
    await mockAliases(page);

    await page.goto("/#/library/movies/item/movie-1");
    await chooseWorkflowStep(page, "Scans");
    await page.getByRole("button", { name: /^Share Audio test scan/ }).click();
    const dialog = page.getByRole("dialog", { name: "Share scan" });
    const share = dialog.getByRole("button", { name: "Share contribution" });
    await expect(dialog.getByText("TMDB movie 2609 · TVDB movie 4182")).toBeVisible();
    await expect(dialog.getByText(/Media IDs from Jellyfin/i)).toBeVisible();
    await expect(share).toBeDisabled();
    expect(posts).toEqual([]);
    await chooseVersion(dialog);
    const summary = dialog.getByRole("region", { name: "Filter summary" });
    await expect(summary).toBeVisible();
    expect(posts[0]?.draft).toMatchObject({ media: null, identity_confirmed: true });
    await expect(dialog.getByText("TMDB movie 2609 · TVDB movie 4182")).toBeVisible();

    await dialog.getByRole("button", { name: "Edit details" }).click();
    await dialog.getByRole("button", { name: "Use another media ID" }).click();
    const reference = dialog.getByLabel("TMDB/TVDB ID or URL");
    await expect(reference).toHaveValue("2609");
    await reference.fill("2610");
    await expect(dialog.getByText("TMDB movie 2610", { exact: true })).toBeVisible();
    expect(posts.at(-1)?.draft.media).toEqual({ provider: "tmdb", entity_type: "movie", reference: "2610" });

    await dialog.getByRole("button", { name: "Use library media IDs" }).click();
    await expect(reference).toHaveCount(0);
    await expect(dialog.getByText("TMDB movie 2609 · TVDB movie 4182")).toBeVisible();
    await expect(share).toBeEnabled();
    expect(posts.at(-1)?.draft.media).toBeNull();
    expect(posts.every(({ path }) => path.endsWith("/preview"))).toBe(true);
    await expectNoAccessibilityViolations(page);
    await expectNoHorizontalPageOverflow(page);
  });

  test(`${width}px exact preview, focus, stale revision, saved retry and cancellation`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    await page.route("**/api/scans/history", (route) => json(route, [completedScan]));
    let job: PublicationJob | null = null;
    let approvalCalls = 0;
    const posts: { path: string; body: unknown }[] = [];
    await page.route(/\/api\/community\/.*/, async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (request.method() === "POST") {
        expect(request.headers()["x-csrf-token"]).toBe("test-csrf-token");
        posts.push({ path, body: request.postDataJSON() });
      }
      if (path.endsWith("/preview")) {
        const fixture = sharingPreviewFixture();
        return json(route, { ...fixture, preview: { ...fixture.preview, warnings: ["audio_fingerprint_unsupported"] } });
      }
      if (path.endsWith("/approve")) {
        expect(request.postDataJSON()).toEqual({ confirmed: true });
        if (++approvalCalls === 1) return json(route, { code: "preview_stale", retryable: false }, 409);
        job = { ...pendingPublication };
        return json(route, job);
      }
      if (path.includes("/publications/")) {
        expect(path).toContain(pendingPublication.operationId);
        job = request.method() === "DELETE" ? { ...pendingPublication, state: "cancel_pending", cancelRequested: true }
          : { ...pendingPublication, state: "paused", phase: "outcome_unknown", errorCode: "network_unavailable" };
        return json(route, job);
      }
      if (request.method() === "DELETE") return json(route, { discarded: true });
      return json(route, { ...sharingContextFixture(), jobs: job ? [job] : [] });
    });
    await mockAliases(page);
    await page.goto("/#/library/movies/item/movie-1");
    await chooseWorkflowStep(page, "Scans");
    const share = page.getByRole("button", { name: /^Share Audio test scan/ });
    await share.click();
    const dialog = page.getByRole("dialog", { name: "Share scan" });
    await chooseVersion(dialog);
    const summary = dialog.getByRole("region", { name: "Filter summary" });
    await expect(summary).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Generate preview" })).toHaveCount(0);
    await expect(dialog.getByRole("checkbox")).toHaveCount(0);
    await expect(dialog.getByRole("list", { name: "Sharing warnings" })).toContainText("Audio fingerprint unavailable for this track.");
    await expect(dialog.getByText(/View detected words in the local scan/)).toBeVisible();
    expect(posts.every((request) => request.path.endsWith("/preview"))).toBe(true);
    await dialog.getByRole("button", { name: "Close", exact: true }).focus();
    await page.keyboard.press("Shift+Tab");
    await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeFocused();
    await expectNoHorizontalPageOverflow(page);
    await expectNoAccessibilityViolations(page);
    await dialog.screenshot({ path: `test-results/css46-preview-${width}.png` });
    await page.keyboard.press("Escape");
    await expect(share).toBeFocused();
    expect(approvalCalls).toBe(0);
    await share.click();
    await chooseVersion(dialog);
    await dialog.getByRole("button", { name: "Share contribution" }).click();
    await expect(dialog.getByRole("alert")).toContainText("The source changed");
    await expect(summary).toBeVisible();
    expect(posts.some((request) => request.path.includes("/publications/"))).toBe(false);
    expect(approvalCalls).toBe(1);
    await dialog.getByRole("button", { name: "Share contribution" }).click();
    await expect(dialog.getByRole("button", { name: "Retry saved contribution" })).toBeEnabled();
    await dialog.getByRole("button", { name: "Close", exact: true }).click();
    const beforeReopen = posts.length;
    await share.click();
    await dialog.getByRole("region", { name: "Saved publications" }).getByRole("button").click();
    expect(posts.slice(beforeReopen).every((request) => request.path.endsWith("/preview"))).toBe(true);
    await dialog.getByRole("button", { name: "Retry saved contribution" }).click();
    await expect(dialog.getByRole("button", { name: "Cancel publication" })).toBeEnabled();
    await dialog.getByRole("button", { name: "Cancel publication" }).click();
    await expect(dialog.getByText(/Cancellation does not delete/)).toBeVisible();
    await expectNoAccessibilityViolations(page);
    await expectNoHorizontalPageOverflow(page);
    for (const canary of ["PRIVATE FULL TRANSCRIPT", "/private/media.mp4", "confirmationSecret", "private_key"]) {
      expect(JSON.stringify(posts)).not.toContain(canary);
      expect(await page.locator("body").textContent()).not.toContain(canary);
    }
  });

  test(`${width}px derived mixed audio preserves public notes, video and immutable review`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    const review = mockReview("saved-derived", "Mixed community review", "source-1");
    await page.route(/\/api\/library-items\/movie-1\/reviews(?:\?.*)?$/, (route) => json(route, [review]));
    await page.route("**/api/reviews/saved-derived", (route) => json(route, review));
    const context = sharingContextFixture("derived");
    context.audioSources.push({ scanId: "scan-b", track: { ...context.audioSources[0].track!, stream_index: 2, language: "fr", title: "French actually analyzed" } });
    const fixture = sharingPreviewFixture("tracked");
    fixture.preview.artifact.findings[0].note = "Public wording";
    fixture.preview.exclusions = [{ event_id: "event-omitted", reason: "other_audio_track", channel: "audio" }];
    const writes: string[] = [];
    await page.route(/\/api\/community\/.*/, async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (route.request().method() === "DELETE") return json(route, { discarded: true });
      if (path.endsWith("/preview")) {
        writes.push(path);
        expect(["scan-a", "scan-b"]).toContain(route.request().postDataJSON().audio_source_scan_id);
        return json(route, fixture);
      }
      return json(route, context);
    });
    page.on("request", (request) => {
      if (request.method() === "PUT" || request.url().includes("/approve") || request.url().includes("/publications/")) writes.push(request.url());
    });
    await mockAliases(page);
    await page.goto("/#/library/movies/item/movie-1");
    await page.getByRole("button", { name: "Open review Mixed community review" }).click();
    await chooseWorkflowStep(page, "Publish");
    const community = page.getByRole("button", { name: "Community", exact: true });
    if (await community.count()) await community.click();
    await page.getByRole("button", { name: "Share Mixed community review" }).click();
    const dialog = page.getByRole("dialog", { name: "Share review" });
    await chooseVersion(dialog);
    await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeDisabled();
    await dialog.getByLabel("Contribution audio source").selectOption("scan-a");
    await expect(dialog.getByRole("list", { name: "Excluded filters" })).toContainText("Audio from another track excluded from 1 filter");
    const table = dialog.getByRole("table", { name: "Filter counts by category" });
    const language = table.getByRole("button", { name: "Language" });
    await expect(table.getByRole("row", { name: /^Language/ }).getByRole("cell")).toHaveText(["1", "1", "0", "1"]);
    await expect(language).toHaveAttribute("aria-expanded", "false");
    await language.focus();
    await page.keyboard.press("Enter");
    await expect(table.getByRole("row", { name: /Language, Swearing/ }).getByRole("cell")).toHaveText(["1", "1", "0", "1"]);
    await dialog.getByText("Public notes (1)", { exact: true }).click();
    await expect(dialog.getByText("Public wording")).toBeVisible();
    await expect(dialog).not.toContainText("event-omitted");
    expect(await dialog.evaluate((element) => element.scrollWidth - element.clientWidth)).toBe(0);
    await expectNoAccessibilityViolations(page);
    await expectNoHorizontalPageOverflow(page);
    await dialog.screenshot({ path: `test-results/css46-derived-${width}.png` });
    await dialog.getByLabel("Contribution audio source").selectOption("scan-b");
    await expect(dialog.getByRole("region", { name: "Filter summary" })).toBeVisible();
    expect(writes).toEqual(Array(2).fill("/api/community/sharing/sources/review/saved-derived/preview"));
  });

  test(`${width}px typed association and unknown public preview for a Jellyfin item without file identity`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const pageErrors: Error[] = [];
    page.on("pageerror", (error) => pageErrors.push(error));
    await mockApi(page);
    const privatePath = "/media/movies/example.mkv";
    await page.route("**/api/scans/history", (route) => json(route, [{ ...completedScan, name: "Manual evidence", origin: "manual" }]));
    const requests: unknown[] = [];
    await page.route(/\/api\/community\/.*/, async (route) => {
      if (route.request().method() === "DELETE") return json(route, { discarded: true });
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON();
        requests.push(body);
        if (body.media.reference.includes("imdb")) return json(route, { code: "invalid_media_reference", retryable: false }, 409);
        if (body.media.reference === planesTmdbUrl) return json(route, submissionPreviewFixture());
        if (body.media.reference === "malformed") return json(route, { previewId: "incomplete" });
        return json(route, sharingPreviewFixture("manual"));
      }
      return json(route, { ...sharingContextFixture("manual"), mediaIdentity: null, audioSources: [{ scanId: "scan-previous", track: null }] });
    });
    await mockAliases(page);
    await page.goto("/#/library/movies/item/movie-1");
    await chooseWorkflowStep(page, "Scans");
    await page.getByRole("button", { name: /^Share Manual evidence/ }).click();
    const dialog = page.getByRole("dialog", { name: "Share scan" });
    await chooseVersion(dialog);
    await dialog.getByLabel("TMDB/TVDB ID or URL").fill("https://www.imdb.com/title/tt123");
    await expect(dialog.getByRole("alert")).toContainText("supported TMDB/TVDB");
    await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeDisabled();
    await dialog.getByLabel("TMDB/TVDB ID or URL").fill("https://www.themoviedb.org/movie/123");
    await expect(dialog.getByText("Audio track unknown. Review required.")).toBeVisible();
    await expect(dialog.getByText("TMDB movie 123", { exact: true })).toBeVisible();
    await dialog.getByLabel("TMDB/TVDB ID or URL").fill("malformed");
    await expect(dialog.getByRole("alert")).toContainText("The sharing preview couldn’t be read");
    await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeDisabled();
    await dialog.getByLabel("TMDB/TVDB ID or URL").fill(planesTmdbUrl);
    await expect(dialog.getByText("Planes, Trains and Automobiles (1987) · Theatrical")).toBeVisible();
    await expect(dialog.getByText("TMDB movie 2609", { exact: true })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeEnabled();
    expect(pageErrors).toEqual([]);
    expect(JSON.stringify(requests)).not.toContain(privatePath);
    expect(JSON.stringify(requests)).not.toContain("video_path");
    expect(await dialog.textContent()).not.toContain(privatePath);
    await expectNoAccessibilityViolations(page);
    await expectNoHorizontalPageOverflow(page);
    await page.screenshot({ path: `test-results/css46-typed-${width}.png` });
  });
}

test("auto-fills a TVDB-only episode using the series ID and aired numbering", async ({ page }) => {
  const work: SubmissionWork = {
    kind: "episode", title: "Example Series", year: 2025, tmdb: null, tvdb: "531", season: 0, episode: 2, lastEpisode: null,
  };
  const scan = { ...completedScan, jellyfin_item_id: "episode-1", item_name: "Episode 1", item_type: "Episode" };
  await mockApi(page);
  await page.route("**/api/scans/history", (route) => json(route, [scan]));
  await page.route(/\/api\/library-items\/episode-1\/scans(?:\?.*)?$/, (route) => json(route, [scan]));
  const posts = await mockLibraryAssociation(page, libraryIdentity(work), work);
  await mockAliases(page);

  await page.goto("/#/library/movies/item/episode-1");
  await chooseWorkflowStep(page, "Scans");
  await page.getByRole("button", { name: /^Share Audio test scan/ }).click();
  const dialog = page.getByRole("dialog", { name: "Share scan" });
  await expect(dialog.getByText("TVDB series 531 · S00E02")).toBeVisible();
  await chooseVersion(dialog);
  await expect(dialog.getByRole("region", { name: "Filter summary" })).toBeVisible();
  await expect(dialog.getByText("TVDB series 531 · S00E02")).toBeVisible();
  expect(posts.map(({ draft }) => draft.media)).toEqual([null]);
  await dialog.getByRole("button", { name: "Edit details" }).click();
  await dialog.getByRole("button", { name: "Use another media ID" }).click();
  await expect(dialog.getByLabel("Provider")).toHaveValue("tvdb");
  await expect(dialog.getByLabel("Entity")).toHaveValue("episode");
  await expect(dialog.getByLabel("TVDB series ID")).toHaveValue("531");
  await expect(dialog.getByLabel("Aired season")).toHaveValue("0");
  await expect(dialog.getByLabel("Aired episode")).toHaveValue("2");
  await expect(dialog.getByLabel("TMDB/TVDB ID or URL")).toBeEmpty();
  await expect(dialog.getByRole("button", { name: "Share contribution" })).toBeDisabled();
  expect(posts.every(({ path }) => path.endsWith("/preview"))).toBe(true);
});
