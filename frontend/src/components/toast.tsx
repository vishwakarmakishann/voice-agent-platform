"use client";

import { CircleAlert, CircleCheck, X } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";

import { cx } from "@/components/ui";

type ToastTone = "success" | "error";
type ToastAction = { label: string; onClick: () => void };
type ToastInput = { message: string; tone?: ToastTone; action?: ToastAction };
type ToastItem = ToastInput & { id: number };

const ToastContext = createContext<((toast: ToastInput) => void) | null>(null);

/** Shows a short message, e.g. toast({ message: "Saved" }) or with an Undo action. */
export function useToast(): (toast: ToastInput) => void {
  const show = useContext(ToastContext);
  if (!show) throw new Error("useToast must be used inside <ToastProvider>");
  return show;
}

const VISIBLE_MS = 5000;

function Toast({ item, onClose }: { item: ToastItem; onClose: () => void }) {
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const timer = window.setTimeout(() => close.current(), VISIBLE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const Icon = item.tone === "error" ? CircleAlert : CircleCheck;
  return (
    <li
      role={item.tone === "error" ? "alert" : "status"}
      className="pointer-events-auto flex items-center gap-3 rounded-card border border-line bg-surface py-2.5 pr-2 pl-3.5 text-sm text-ink shadow-popover"
    >
      <Icon className={cx("size-4 shrink-0", item.tone === "error" ? "text-bad" : "text-good")} aria-hidden />
      <span className="min-w-0 flex-1">{item.message}</span>
      {item.action && (
        <button
          type="button"
          onClick={() => {
            item.action?.onClick();
            onClose();
          }}
          className="rounded-control px-2 py-1 font-medium text-accent hover:bg-hover"
        >
          {item.action.label}
        </button>
      )}
      <button
        type="button"
        onClick={onClose}
        aria-label="Dismiss"
        className="flex size-7 items-center justify-center rounded-control text-ink-3 hover:bg-hover"
      >
        <X className="size-3.5" aria-hidden />
      </button>
    </li>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const nextId = useRef(0);
  const show = useCallback((toast: ToastInput) => {
    nextId.current += 1;
    const item = { ...toast, id: nextId.current };
    setToasts((prev) => [...prev.slice(-2), item]); // at most three at a time
  }, []);
  const remove = (id: number) => setToasts((prev) => prev.filter((t) => t.id !== id));

  return (
    <ToastContext.Provider value={show}>
      {children}
      {/* Phones: above the tab bar. Wide screens: bottom right. */}
      <ol
        aria-live="polite"
        className="pointer-events-none fixed inset-x-3 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-50 flex flex-col gap-2 lg:inset-x-auto lg:right-5 lg:bottom-5 lg:w-96"
      >
        {toasts.map((item) => (
          <Toast key={item.id} item={item} onClose={() => remove(item.id)} />
        ))}
      </ol>
    </ToastContext.Provider>
  );
}
