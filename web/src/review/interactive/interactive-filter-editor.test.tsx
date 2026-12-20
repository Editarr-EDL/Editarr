import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ReviewFilter } from "../../api/api-review-types";
import type { FilterEditorProps } from "./interactive-filter-editor";
import { InteractiveFilterEditor } from "./interactive-filter-editor";
import { FilterTypeChoice } from "./interactive-filter-type";
import { ModalDialog } from "../../ui/ModalDialog";

const filter: ReviewFilter = {
  id: "f", source_scan_id: "scan", source_finding_id: 1, source: "audio", category: null, subcategory: null, severity: null,
  mcf_channel: "audio", mcf_comment: null, label: null, details: null, group_key: null, link_id: null, start_seconds: 10, end_seconds: 12,
  confidence: null, edit_action: "mute", selected: true,
};

function renderEditor(overrides: Partial<FilterEditorProps> = {}) {
  const props: FilterEditorProps = {
    filter, isNew: true, type: null, typeEditable: true, typeNote: null, onTypeChange: vi.fn(),
    registry: { families: [] }, registryError: null, time: 10, duration: 100, rangePlaying: false,
    rangeOptions: { lead: true, apply: false, loop: true }, severityLocked: false, required: false,
    metadataEditable: true, cuesEditable: true, filtersEditable: true, onRangeOptionsChange: vi.fn(), onToggleRange: vi.fn(),
    onChange: vi.fn(), onSeek: vi.fn(), onDelete: vi.fn(), onDone: vi.fn(), ...overrides,
  };
  render(<InteractiveFilterEditor {...props} />);
  return props;
}

describe("interactive filter editor type", () => {
  afterEach(cleanup);

  it("locks every other control until audio or video is chosen", () => {
    const props = renderEditor();
    expect(screen.getByText("Choose audio or video to continue.")).toBeVisible();
    for (const name of ["Start time", "End time", "Details", "Description"]) expect(screen.getByLabelText(name)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Set start to playhead" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "▶ Play filter range" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /Enabled/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Done · resume playback" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(props.onDelete).toHaveBeenCalled();
    expect(screen.queryByRole("radiogroup", { name: "Action" })).toBeNull();

    fireEvent.click(screen.getByRole("radio", { name: /^Video/ }));
    expect(props.onTypeChange).toHaveBeenCalledWith("visual");
    fireEvent.keyDown(screen.getByRole("radio", { name: /^Audio/ }), { key: "ArrowRight" });
    expect(props.onTypeChange).toHaveBeenCalledTimes(2);
  });

  it("unlocks the editor once a type is chosen, without an action control", () => {
    renderEditor({ type: "audio" });
    expect(screen.getByRole("radio", { name: /^Audio/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Start time")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Done · resume playback" })).toBeEnabled();
    expect(screen.queryByText("Choose audio or video to continue.")).toBeNull();
    expect(screen.queryByRole("radio", { name: /Mute audio|Skip video/ })).toBeNull();
  });

  it("shows a detected filter's type read-only", () => {
    const props = renderEditor({ isNew: false, type: "audio", typeEditable: false, typeNote: "Detected from audio — type is fixed" });
    expect(screen.getByText("Detected from audio — type is fixed")).toBeVisible();
    for (const name of [/^Audio/, /^Video/]) expect(screen.getByRole("radio", { name })).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /^Video/ }));
    expect(props.onTypeChange).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Start time")).toBeEnabled();
  });
});

it("keeps the modal Tab trap off the unselected type card", () => {
  const onChange = vi.fn();
  render(<ModalDialog labelledBy="heading" onClose={vi.fn()}>
    <h2 id="heading">Filter</h2>
    <FilterTypeChoice value="audio" editable note={null} onChange={onChange} />
    <button type="button">Done</button>
  </ModalDialog>);
  const audio = screen.getByRole("radio", { name: /Audio/ });
  const video = screen.getByRole("radio", { name: /Video/ });
  const done = screen.getByRole("button", { name: "Done" });
  expect(video).toHaveAttribute("tabindex", "-1");
  audio.focus();
  fireEvent.keyDown(audio, { key: "Tab" });
  expect(done).toHaveFocus();
  fireEvent.keyDown(done, { key: "Tab", shiftKey: true });
  expect(audio).toHaveFocus();
  fireEvent.keyDown(audio, { key: "Tab", shiftKey: true });
  expect(done).toHaveFocus();
  expect(onChange).not.toHaveBeenCalled();
});
