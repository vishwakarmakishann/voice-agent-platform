"use client";

import { createContext, type ReactNode, useCallback, useContext, useRef, useState } from "react";

import { Dialog } from "@/components/dialog";
import { Button } from "@/components/ui";

type ConfirmOptions = {
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  /** Red confirm button, for actions that remove something. */
  destructive?: boolean;
};

const ConfirmContext = createContext<((options: ConfirmOptions) => Promise<boolean>) | null>(null);

/** Asks the user to confirm, in a dialog: `if (await confirm({...})) ...`. */
export function useConfirm(): (options: ConfirmOptions) => Promise<boolean> {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error("useConfirm must be used inside <ConfirmProvider>");
  return confirm;
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<((answer: boolean) => void) | null>(null);

  const confirm = useCallback((next: ConfirmOptions) => {
    resolver.current?.(false); // a previous question left open counts as cancelled
    setOptions(next);
    return new Promise<boolean>((resolve) => {
      resolver.current = resolve;
    });
  }, []);

  function answer(value: boolean) {
    resolver.current?.(value);
    resolver.current = null;
    setOptions(null);
  }

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <Dialog
        open={options !== null}
        title={options?.title ?? ""}
        description={options?.description}
        onClose={() => answer(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => answer(false)}>
              Cancel
            </Button>
            <Button variant={options?.destructive ? "danger" : "primary"} onClick={() => answer(true)}>
              {options?.confirmLabel}
            </Button>
          </>
        }
      />
    </ConfirmContext.Provider>
  );
}
