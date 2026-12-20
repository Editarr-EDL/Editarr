import { expect, it } from "vitest";

import type { NewManualReviewFilter } from "../api/api-review-types";
import { manualDraftRows, manualFilterPayload } from "./review-manual-draft";

const manual: NewManualReviewFilter = {
  id: "manual-1", source: "audio", category: "language", subcategory: "swearing", severity: "low",
  mcf_channel: "audio", mcf_comment: null, label: "word", details: null, group_key: null,
  start_seconds: 1, end_seconds: 2, confidence: null, edit_action: "mute", selected: true,
};

it("drops a link_id copied onto a manual draft from the create/save payload", () => {
  const [payload] = manualFilterPayload([{ ...manual, link_id: "clip-1" } as NewManualReviewFilter]);
  expect(payload).toEqual(manual);
  expect(payload).not.toHaveProperty("link_id");
});

it("shows manual drafts as unlinked review rows", () => {
  expect(manualDraftRows([manual])[0].link_id).toBeNull();
});
