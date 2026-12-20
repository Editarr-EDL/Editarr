import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { ScanCapabilities } from "../api/api-system-types";
import { AuthenticationGate } from "../auth/auth-gate";
import { sensitivityCapabilities } from "../scans/audio-sensitivity-test-fixtures";
import { completeScan, installProductionApi, json } from "./app-test-fixtures";
import { chooseModel, modelPicker } from "./new-scan-test-helpers";
import { openWorkflowStep } from "./review-workflow-test-helpers";

let request: Record<string, unknown> | null = null;

/** Open the New Scan dialog for the example movie with `capabilities`, capturing the queued scan in `request`. */
async function openNewScan(capabilities: ScanCapabilities) {
  const baseApi = installProductionApi();
  vi.stubGlobal("fetch", vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(String(input), "http://editarr.test");
    if (url.pathname === "/api/capabilities") return json(capabilities);
    if (url.pathname === "/api/scans" && init?.method === "POST") {
      request = JSON.parse(String(init.body));
      return json({ ...completeScan(), id: "queued-audio", scan_id: 8, status: "queued" }, 201);
    }
    return baseApi(input, init);
  }));
  window.location.hash = "#/library/movies";
  render(<AuthenticationGate><App /></AuthenticationGate>);
  fireEvent.click(await screen.findByRole("button", { name: "Open Example Movie" }));
  await openWorkflowStep("Scans");
  fireEvent.click(await screen.findByRole("button", { name: "New Scan" }));
  const dialog = screen.getByRole("dialog", { name: "New Scan" });
  await waitFor(() => expect(modelPicker(dialog, "Transcriber")).toBeEnabled());
  return dialog;
}

async function addToQueue(dialog: HTMLElement) {
  const add = within(dialog).getByRole("button", { name: "Add to Queue" });
  await waitFor(() => expect(add).toBeEnabled());
  fireEvent.click(add);
  await waitFor(() => expect(request).not.toBeNull());
}

const stat = (dialog: HTMLElement, term: string) => within(dialog).getByText(term, { selector: "dt" }).parentElement!;

describe("New Scan audio sensitivity", () => {
  beforeEach(() => { window.localStorage.clear(); request = null; });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("defaults to Simple and Balanced, with its estimate, models and download status", async () => {
    const dialog = await openNewScan(sensitivityCapabilities());
    expect(within(dialog).getByRole("tab", { name: "Simple" })).toHaveAttribute("aria-selected", "true");
    expect(within(dialog).getByRole("tabpanel")).toHaveAccessibleName("Simple");
    expect(within(dialog).queryByRole("button", { name: /^Change Filter/ })).toBeNull();
    const slider = within(dialog).getByRole("slider", { name: "Sensitivity" });
    expect(slider).toHaveValue("2");
    expect(slider).toHaveAttribute("aria-valuetext", "Balanced, catches about 88%");
    expect(stat(dialog, "Catches")).toHaveTextContent("~88%of sexual & profane lines");
    expect(stat(dialog, "Flags correct")).toHaveTextContent("~60%precision");
    expect(stat(dialog, "False flags")).toHaveTextContent("~77per 2-hour film");
    expect(stat(dialog, "Memory")).toHaveTextContent("~2.6 GB~5 s per film");
    expect(within(dialog).getByRole("list", { name: "Models in Balanced" })).toHaveTextContent(
      "enguard tiny-guard 2Menguard tiny-guard 8MCobuildX profanity 17Mbetter-profanityNO BLASPHEMY rules");
    expect(dialog).toHaveTextContent(
      "Blasphemy: catches ~55% · ~2 false flags per 2-hour film · NO BLASPHEMY rules. Sincere religious speech isn’t flagged.");
    expect(dialog).toHaveTextContent("any one flags");
    expect(dialog).toHaveTextContent("Downloads 1.1 GB first");
    expect(dialog).toHaveTextContent("Will runWhisper Base → then Balanced sensitivity");

    await addToQueue(dialog);
    expect(request).toMatchObject({ scan_audio: true, audio_model: "whisper", audio_filter: "sensitivity_balanced" });
  });

  it("estimates the whole scan time from the transcriber and Qwen categorization", async () => {
    const capabilities = sensitivityCapabilities();
    capabilities.audio_scan_time_estimates = {
      transcriber_seconds_per_audio_hour: { whisper: 340, apple_speech: 35 },
      qwen_categorization_seconds_per_finding: 1.5,
      qwen_load_seconds: 10,
    };
    const withQwen = { ...capabilities, model_capabilities: [
      ...capabilities.model_capabilities!, { ...capabilities.model_capabilities![0], id: "qwen3_vl" }] };
    // Whisper 340 s/h × 2 h ≈ 11 min; Qwen blasphemy 79 s/h × 2 h ≈ 3 min;
    // Qwen rating 10 s + (96.2 + 7.6 findings/h) × 2 h × 1.5 s ≈ 5 min.
    let dialog = await openNewScan(withQwen);
    // The peak includes the Qwen blasphemy check (7.7 GB) on top of the sentence filters.
    expect(stat(dialog, "Memory")).toHaveTextContent("~10.3 GBpeak while scanning");
    expect(dialog).toHaveTextContent("Blasphemy: catches ~69% · ~3 false flags per 2-hour film · NO BLASPHEMY rules and a Qwen check.");
    expect(within(dialog).getByRole("list", { name: "Models in Balanced" })).toHaveTextContent("Qwen blasphemy check");
    expect(dialog).toHaveTextContent("About 19 min for a 2-hour film: transcription ~11 min (Whisper Base) · detection ~5 s · "
      + "Qwen blasphemy check ~3 min · Qwen rating each finding ~5 min.");
    cleanup();

    dialog = await openNewScan(capabilities);
    expect(dialog).toHaveTextContent("About 11 min for a 2-hour film: transcription ~11 min (Whisper Base) · detection ~5 s.");
    cleanup();

    // Without a Qwen memory figure the memory is labelled as the sentence filters' alone.
    dialog = await openNewScan({ ...withQwen, audio_sensitivity: { ...withQwen.audio_sensitivity!, blasphemy: undefined } });
    expect(stat(dialog, "Memory")).toHaveTextContent("~2.6 GBsentence filters, without Qwen");
  });

  it("moves between levels with the slider and notch labels and submits the chosen rule", async () => {
    const dialog = await openNewScan(sensitivityCapabilities());
    const slider = within(dialog).getByRole("slider", { name: "Sensitivity" });
    fireEvent.change(slider, { target: { value: "0" } });
    expect(slider).toHaveAttribute("aria-valuetext", "Precise, catches about 83%");
    expect(stat(dialog, "False flags")).toHaveTextContent("~25");
    expect(dialog).toHaveTextContent("3 of 7 must agree");

    fireEvent.click(within(dialog).getByRole("button", { name: "Thorough 90%" }));
    expect(slider).toHaveValue("3");
    expect(within(dialog).getByRole("button", { name: "Thorough 90%" })).toHaveAttribute("aria-pressed", "true");
    expect(stat(dialog, "Catches")).toHaveTextContent("~90%");
    expect(dialog).toHaveTextContent("Will runWhisper Base → then Thorough sensitivity");
    await chooseModel(dialog, "Transcriber", "Apple Speech");

    await addToQueue(dialog);
    expect(request).toMatchObject({ audio_model: "apple_speech", audio_filter: "sensitivity_thorough" });
  });

  it("skips unavailable levels and starts at the nearest available one", async () => {
    const dialog = await openNewScan(sensitivityCapabilities(["sensitivity_balanced", "sensitivity_careful"]));
    const slider = within(dialog).getByRole("slider", { name: "Sensitivity" });
    expect(slider).toHaveAttribute("aria-valuetext", "Thorough, catches about 90%");
    const careful = within(dialog).getByRole("button", { name: "Careful 86%" });
    expect(careful).toHaveAttribute("aria-disabled", "true");
    expect(careful).toHaveAttribute("title", "A required package isn’t installed on this server");
    fireEvent.click(careful);
    expect(slider).toHaveValue("3");
    fireEvent.change(slider, { target: { value: "2" } });
    expect(slider).toHaveAttribute("aria-valuetext", "Precise, catches about 83%");
  });

  it("shows the filter pickers with estimates in Advanced and remembers the mode", async () => {
    let dialog = await openNewScan(sensitivityCapabilities());
    const simpleTab = within(dialog).getByRole("tab", { name: "Simple" });
    act(() => simpleTab.focus());
    fireEvent.keyDown(simpleTab, { key: "ArrowRight" });
    const advancedTab = within(dialog).getByRole("tab", { name: "Advanced" });
    expect(advancedTab).toHaveAttribute("aria-selected", "true");
    expect(advancedTab).toHaveFocus();
    expect(within(dialog).queryByRole("slider")).toBeNull();
    expect(modelPicker(dialog, "Filter").closest(".model-picker")).toHaveTextContent("Recall 84%Precision 79%13 false/hMemory ~60 MB");

    fireEvent.click(modelPicker(dialog, "Filter"));
    const listbox = await screen.findByRole("listbox", { name: "Filter" });
    const names = within(listbox).getAllByRole("option").map((option) => option.querySelector(".model-picker-name")?.textContent);
    expect(names).toEqual(expect.arrayContaining(["enguard tiny-guard 2M", "enguard small-guard 32M", "uget sexual content",
      "CobuildX profanity 17M", "Qwen"]));
    expect(names.some((name) => /Balanced|Precise|Maximum/.test(name ?? ""))).toBe(false);
    expect(within(listbox).getByRole("option", { name: /^CobuildX profanity 17M/ }))
      .toHaveAccessibleDescription(expect.stringContaining("Estimated recall 74%, precision 82%, 7.6 false flags per hour, memory ~1.9 GB."));
    expect(within(listbox).getByRole("option", { name: /^Qwen/ })).toHaveTextContent("Partial sample");
    fireEvent.click(within(listbox).getByRole("option", { name: /^CobuildX profanity 17M/ }));
    expect(dialog).toHaveTextContent("Will runWhisper Base → then CobuildX profanity 17M");
    await addToQueue(dialog);
    expect(request).toMatchObject({ audio_filter: "cbx_profanity_17m" });

    cleanup();
    request = null;
    dialog = await openNewScan(sensitivityCapabilities());
    expect(within(dialog).getByRole("tab", { name: "Advanced" })).toHaveAttribute("aria-selected", "true");
    const keys = Array.from({ length: window.localStorage.length }, (_, index) => window.localStorage.key(index) ?? "");
    expect(keys.filter((key) => key.endsWith(".new-scan.audio-mode")).map((key) => window.localStorage.getItem(key))).toEqual(["advanced"]);
  });

  it("shows only the Advanced pickers when the server has no sensitivity rules", async () => {
    const capabilities = sensitivityCapabilities();
    delete capabilities.audio_sensitivity;
    const dialog = await openNewScan(capabilities);
    expect(within(dialog).queryByRole("tablist")).toBeNull();
    expect(within(dialog).queryByRole("slider")).toBeNull();
    expect(modelPicker(dialog, "Filter")).toHaveAccessibleName("Change Filter: better-profanity");
  });
});
