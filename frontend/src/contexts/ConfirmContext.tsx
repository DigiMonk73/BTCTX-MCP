import React, { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import ConfirmDialog from "../components/ConfirmDialog";
import { ConfirmContext, type ConfirmFn, type ConfirmOptions } from "./useConfirm";

interface PendingConfirm {
  options: ConfirmOptions;
  opener: HTMLElement | null;
  resolve: (confirmed: boolean) => void;
}

interface ConfirmProviderProps {
  children: ReactNode;
  /** Route identity (location.key from App): a navigation cancels an open confirm dialog. */
  routeKey?: string;
}

export function ConfirmProvider({ children, routeKey }: ConfirmProviderProps) {
  const [pending, setPending] = useState<PendingConfirm | null>(null);
  // Mirror in a ref so a rapid double-click before re-render sees the open dialog synchronously.
  const pendingRef = useRef<PendingConfirm | null>(null);

  const settle = useCallback((confirmed: boolean) => {
    const current = pendingRef.current;
    if (!current) return;
    pendingRef.current = null;
    setPending(null);
    // Restore focus synchronously when closing so a caller resuming after `await`
    // (such as usePastYearWarning capturing its opener on Delete or Import) still
    // reads the trigger button as document.activeElement.
    if (current.opener?.isConnected) current.opener.focus();
    current.resolve(confirmed);
  }, []);

  const askConfirm = useCallback<ConfirmFn>((options) => {
    if (pendingRef.current) return Promise.resolve(false);
    const active = document.activeElement;
    const opener = active instanceof HTMLElement && active !== document.body ? active : null;
    return new Promise<boolean>((resolve) => {
      const next: PendingConfirm = { options, opener, resolve };
      pendingRef.current = next;
      setPending(next);
    });
  }, []);

  // Leaving the page (Back, Forward, session redirect) cancels any open dialog cleanly.
  useEffect(() => {
    settle(false);
  }, [routeKey, settle]);

  useEffect(() => () => settle(false), [settle]);

  const handleConfirm = useCallback(() => settle(true), [settle]);
  const handleCancel = useCallback(() => settle(false), [settle]);

  return (
    <ConfirmContext.Provider value={askConfirm}>
      {children}
      {pending && (
        <ConfirmDialog
          options={pending.options}
          onConfirm={handleConfirm}
          onCancel={handleCancel}
        />
      )}
    </ConfirmContext.Provider>
  );
}
