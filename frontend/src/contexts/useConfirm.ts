import { createContext, useContext } from "react";

export interface ConfirmOptions {
  /** Dialog heading (`<h3>`). */
  title: string;
  /** Question text (`\n\n` starts a new paragraph). */
  message: string;
  /** Label on the confirming button. */
  confirmLabel: string;
  /** Label on the cancel button (default `"Cancel"`). */
  cancelLabel?: string;
  /** Style the confirming button as destructive (`btn-danger`). */
  danger?: boolean;
  /** Use the standard 460px dialog width instead of `.dialog-narrow` (360px). */
  wide?: boolean;
}

export type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;

const missingProvider: ConfirmFn = () => {
  throw new Error("useConfirm must be used within a ConfirmProvider");
};

// Kept apart from ConfirmContext.tsx so that file exports only components
// (React Fast Refresh requirement).
export const ConfirmContext = createContext<ConfirmFn>(missingProvider);

export function useConfirm(): ConfirmFn {
  return useContext(ConfirmContext);
}
