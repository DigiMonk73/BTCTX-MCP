import { waitFor } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

/** Wait for a dialog button's post-open click guard to clear, then click it. */
export async function clickDialogButton(user: UserEvent, button: HTMLElement): Promise<void> {
  await waitFor(() => {
    if (button.classList.contains("dialog-click-guard")) throw new Error("still guarded");
  }, { timeout: 2000 });
  await user.click(button);
}
