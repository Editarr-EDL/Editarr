import { useEffect, useRef, type ReactNode, type RefObject } from "react";

import { useModalFocus } from "./use-modal-focus";

export function ModalDialog({
  labelledBy,
  className = "",
  onClose,
  returnFocusRef,
  children,
}: {
  labelledBy: string;
  className?: string;
  onClose?: () => void;
  returnFocusRef?: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const dialogRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      const dialog = dialogRef.current;
      const modals = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
      if (event.key !== "Escape" || event.defaultPrevented || !onClose || !dialog || dialog.contains(document.activeElement)
        || modals[modals.length - 1] !== dialog) return;
      event.preventDefault();
      onClose();
    };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [onClose]);

  const trapTab = useModalFocus(dialogRef, { returnFocusRef });

  const handleKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    if (event.key === "Tab") {
      trapTab(event);
      return;
    }
    // An open tooltip or menu inside the dialog already handled this Escape.
    if (event.key !== "Escape" || event.defaultPrevented) return;
    // Nested dialogs share this keydown as it bubbles, so only the innermost one handles it.
    event.preventDefault();
    event.stopPropagation();
    onClose?.();
  };

  return <div className="modal-backdrop" role="presentation">
    <section
      className={`scan-popover ${className}`.trim()}
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={labelledBy}
      tabIndex={-1}
      onKeyDown={handleKeyDown}
    >
      {children}
    </section>
  </div>;
}

