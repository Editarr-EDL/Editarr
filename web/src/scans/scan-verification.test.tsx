import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { fetchDraftFilterPreview } from "../api/api-reviews";
import { previewScanReuse } from "../api/api-stable-media";
import { completeScan } from "../test/app-test-fixtures";
import { ScanVerificationDialog } from "./scan-verification";

vi.mock("../api/api-reviews", () => ({ fetchDraftFilterPreview: vi.fn() }));
vi.mock("../api/api-stable-media", () => ({ previewScanReuse: vi.fn() }));
vi.mock("./use-audio-tracks", () => ({
  useAudioTracks: () => ({ ready: true, selection: null, prepare: async () => ({ track: { stream_index: 1 } }) }),
}));
vi.mock("./use-verification-transcript", () => ({
  useVerificationTranscript: () => ({ status: "ready", markMissing: vi.fn() }),
}));

afterEach(cleanup);

it("requires playback of the video for a cue that affects audio and video", async () => {
  vi.mocked(previewScanReuse).mockResolvedValue({
    version_id: "target-version", source_scan_id: "combined", token: "token", exact: false,
    verified_channels: ["audio", "video"], anchors: [], issues: [],
    cues: [{ source_finding_id: 1, channel: "both", source_start: 10, source_end: 12, target_start: 11, target_end: 13 }],
  });
  vi.mocked(fetchDraftFilterPreview).mockResolvedValue(new Blob());
  const objectURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:preview");
  try {
    render(<ScanVerificationDialog
      scan={completeScan({ id: "combined", scan_audio: true, scan_video: true })}
      originalName="Earlier version" itemName="Movie" targetName="Current version"
      target={{ source: "jellyfin", item_id: "item", media_source_id: "source-1" }}
      currentScans={[]} submittedAudioScan={null} mayStartAudioScan={false}
      onStartAudioScan={vi.fn()} onClose={vi.fn()} onApproved={vi.fn()} onApprovalError={vi.fn()}
    />);
    fireEvent.click(screen.getByRole("button", { name: "Preview alignment" }));
    const approve = await screen.findByRole("button", { name: "Continue to approval" });
    expect(approve).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Preview at 00:11.000" }));
    const clip = await screen.findByLabelText("Target cue preview");
    expect(clip.tagName).toBe("VIDEO");
    expect(fetchDraftFilterPreview).toHaveBeenCalledWith(expect.anything(),
      expect.objectContaining({ source: "visual", edit_action: "skip", start_seconds: 11, audio_track_index: 1 }),
      expect.anything());
    fireEvent.play(clip);
    expect(approve).toBeDisabled();
    fireEvent.playing(clip);
    await waitFor(() => expect(approve).toBeEnabled());
  } finally {
    objectURL.mockRestore();
  }
});

it("compares the original dialogue with this version's transcript for each cue", async () => {
  vi.mocked(previewScanReuse).mockResolvedValue({
    version_id: "target-version", source_scan_id: "audio", token: "token", exact: false,
    verified_channels: ["audio"], anchors: [], issues: [],
    cues: [
      { source_finding_id: 1, channel: "audio", source_start: 10, source_end: 11, target_start: 12, target_end: 13,
        category: "language", subcategory: "swearing", label: "fuck", original_text: "Fuck you, fuck this table.",
        target_dialogue: { before: "Okay.", matched: "Fuck you,", after: "fuck this table." } },
      { source_finding_id: 2, channel: "audio", source_start: 40, source_end: 41, target_start: null, target_end: null,
        category: "language", subcategory: "swearing", label: "shit", original_text: "Oh, shit!" },
    ],
  });
  render(<ScanVerificationDialog
    scan={completeScan({ id: "audio", scan_audio: true })}
    originalName="Earlier version" itemName="Movie" targetName="Current version"
    target={{ source: "jellyfin", item_id: "item", media_source_id: "source-1" }}
    currentScans={[]} submittedAudioScan={null} mayStartAudioScan={false}
    onStartAudioScan={vi.fn()} onClose={vi.fn()} onApproved={vi.fn()} onApprovalError={vi.fn()}
  />);
  fireEvent.click(screen.getByRole("button", { name: "Preview alignment" }));
  const table = await screen.findByRole("region", { name: "Proposed cue times" });
  expect(within(table).getByRole("columnheader", { name: "Dialogue" })).toBeInTheDocument();
  const [, aligned, pending] = within(table).getAllByRole("row");
  expect(within(aligned).getByText("Audio · Language · Swearing")).toBeInTheDocument();
  // "fuck" appears twice in the saved line, so it is flagged separately rather than guessed.
  expect(aligned).toHaveTextContent("OriginalFuck you, fuck this table. Flagged: fuck");
  expect(aligned.querySelectorAll("mark")[1]).toHaveTextContent(/^Fuck you,$/);
  expect(aligned).toHaveTextContent("This versionOkay. Fuck you, fuck this table.");
  expect(pending).toHaveTextContent("This versionNot aligned");
});

it("keeps the target comparison when no cue has dialogue nearby", async () => {
  vi.mocked(previewScanReuse).mockResolvedValue({
    version_id: "target-version", source_scan_id: "audio", token: "token", exact: false,
    verified_channels: ["audio"], anchors: [], issues: [], target_dialogue_available: true,
    cues: [{ source_finding_id: 1, channel: "audio", source_start: 10, source_end: 12, target_start: 11, target_end: 13 }],
  });
  render(<ScanVerificationDialog
    scan={completeScan({ id: "audio", scan_audio: true })}
    originalName="Earlier version" itemName="Movie" targetName="Current version"
    target={{ source: "jellyfin", item_id: "item", media_source_id: "source-1" }}
    currentScans={[]} submittedAudioScan={null} mayStartAudioScan={false}
    onStartAudioScan={vi.fn()} onClose={vi.fn()} onApproved={vi.fn()} onApprovalError={vi.fn()}
  />);
  fireEvent.click(screen.getByRole("button", { name: "Preview alignment" }));
  const table = await screen.findByRole("region", { name: "Proposed cue times" });
  const [, row] = within(table).getAllByRole("row");
  expect(row).toHaveTextContent("This versionNo dialogue near this time");
});
