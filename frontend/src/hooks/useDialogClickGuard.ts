// Ignore pointer clicks on a dialog's buttons during the first moment it is on
// screen (#1135): a stray second click of a double-click on the trigger or on a
// preceding confirm dialog cannot land on a confirm or "Save anyway / Delete
// anyway" button before the user has seen the new dialog. Keyboard activation
// (Enter / Space, event.detail === 0) is unaffected because focus starts on Cancel.
import { useLayoutEffect, useState, type MouseEvent } from "react";

export const DIALOG_CLICK_GUARD_MS = 500;

export function useDialogClickGuard(resetKey: unknown) {
  const [pointerReady, setPointerReady] = useState(false);

  useLayoutEffect(() => {
    const openedAt = performance.now();
    setPointerReady(false);
    let timer = 0;
    const arm = () => {
      const remaining = DIALOG_CLICK_GUARD_MS - (performance.now() - openedAt);
      if (remaining > 0) {
        timer = window.setTimeout(arm, Math.ceil(remaining));
      } else {
        setPointerReady(true);
      }
    };
    timer = window.setTimeout(arm, DIALOG_CLICK_GUARD_MS);
    return () => window.clearTimeout(timer);
  }, [resetKey]);

  const guardClick = (action: () => void) => (e: MouseEvent<HTMLButtonElement>) => {
    if (e.detail > 0 && !pointerReady) return;
    action();
  };

  const buttonClass = (base: string) => (pointerReady ? base : `${base} dialog-click-guard`);

  return { pointerReady, guardClick, buttonClass };
}
