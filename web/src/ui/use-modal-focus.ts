import { useCallback, useEffect, type KeyboardEvent, type RefObject } from "react";

export const modalFocusableSelector = [
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[href]",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

/** Controls inside `root` that Tab can reach, in DOM order. The selector alone also matches
 * roving-tabindex items (`tabindex="-1"`), controls in a disabled fieldset, and hidden or inert content. */
export function tabbableElements(root: ParentNode): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(modalFocusableSelector)).filter((element) =>
    element.tabIndex >= 0 && !element.matches(":disabled") && !element.closest("[hidden], [inert]"));
}

/** Move focus into a modal while it is mounted, return it on close, and keep Tab inside it.
 * Escape is left to the caller, since modals close or step back in different ways.
 * @param dialogRef The modal element; it should have `tabIndex={-1}` so it can take focus itself.
 * @param options.returnFocusRef Element to focus on close instead of the one focused when the modal opened.
 * @param options.initialFocus Focus the modal's first control (default) or the modal element itself.
 * @returns A keydown handler for the modal element that traps Tab and ignores other keys.
 */
export function useModalFocus(dialogRef: RefObject<HTMLElement | null>, {
  returnFocusRef, initialFocus = "first",
}: { returnFocusRef?: RefObject<HTMLElement | null>; initialFocus?: "first" | "dialog" } = {}) {
  useEffect(() => {
    const previouslyFocused = returnFocusRef?.current || (
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    );
    const frame = window.requestAnimationFrame(() => {
      const dialog = dialogRef.current;
      // A late frame must not pull back focus that Tab already moved into the dialog.
      if (!dialog || dialog.contains(document.activeElement)) return;
      const first = initialFocus === "first" ? tabbableElements(dialog)[0] : null;
      (first || dialog).focus();
    });
    return () => {
      window.cancelAnimationFrame(frame);
      if (previouslyFocused?.isConnected) previouslyFocused.focus();
    };
  }, [dialogRef, returnFocusRef, initialFocus]);

  return useCallback((event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Tab") return;
    // Nested dialogs share this keydown as it bubbles, so only the innermost one handles it.
    event.preventDefault();
    event.stopPropagation();
    const dialog = dialogRef.current;
    const modals = document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]');
    const topmost = modals[modals.length - 1];
    if (topmost && topmost !== dialog) {
      (tabbableElements(topmost)[0] || topmost).focus();
      return;
    }
    const focusable = dialog ? tabbableElements(dialog) : [];
    if (!focusable.length) {
      dialog?.focus();
      return;
    }
    const currentIndex = focusable.indexOf(document.activeElement as HTMLElement);
    const nextIndex = event.shiftKey
      ? (currentIndex <= 0 ? focusable.length - 1 : currentIndex - 1)
      : (currentIndex < 0 || currentIndex === focusable.length - 1 ? 0 : currentIndex + 1);
    focusable[nextIndex].focus();
  }, [dialogRef]);
}
