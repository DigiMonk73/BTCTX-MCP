// Styled yes/no confirmation dialog, instead of the browser's confirm (#1135).
// Matches DeleteAccountDialog, PastYearDialog and "Discard changes?": Cancel is
// focused first so Enter or Space confirms nothing, Escape takes Cancel before
// any panel underneath sees the key, and Tab stays inside the dialog.
import React, { useEffect, useLayoutEffect, useRef } from "react";
import type { ConfirmOptions } from "../contexts/useConfirm";
import { useDialogClickGuard } from "../hooks/useDialogClickGuard";
import { keepFocusIn } from "../utils/dialogFocus";

interface ConfirmDialogProps {
  options: ConfirmOptions;
  onConfirm: () => void;
  onCancel: () => void;
}

const ConfirmDialog: React.FC<ConfirmDialogProps> = ({ options, onConfirm, onCancel }) => {
  const dialog = useRef<HTMLDivElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const { guardClick, buttonClass } = useDialogClickGuard(options);

  // Cancel first, so Enter or Space straight away confirms nothing.
  useLayoutEffect(() => {
    cancelButton.current?.focus();
  }, [options]);

  // Capture phase on document so Escape closes this dialog without also closing
  // TransactionPanel behind it (TransactionPanel listens in bubble phase and checks defaultPrevented).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCancel();
      }
      keepFocusIn(dialog.current, e);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onCancel]);

  const paragraphs = options.message.split(/\n\n+/);
  const bodyIds = paragraphs.map((_, i) => `confirm-dialog-body-${i}`);
  const widthClass = options.wide ? "dialog card" : "dialog dialog-narrow card";

  return (
    <div className="dialog-backdrop">
      <div
        ref={dialog}
        tabIndex={-1}
        className={widthClass}
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        aria-describedby={bodyIds.join(" ")}
      >
        <h3 id="confirm-dialog-title" className="card-title">{options.title}</h3>
        {paragraphs.map((text, i) => (
          <p key={bodyIds[i]} id={bodyIds[i]}>{text}</p>
        ))}
        <div className="dialog-actions">
          <button
            ref={cancelButton}
            type="button"
            className={buttonClass("btn btn-secondary")}
            onClick={guardClick(onCancel)}
          >
            {options.cancelLabel ?? "Cancel"}
          </button>
          <button
            type="button"
            className={buttonClass(options.danger ? "btn btn-danger" : "btn btn-primary")}
            onClick={guardClick(onConfirm)}
          >
            {options.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
};

export default ConfirmDialog;
