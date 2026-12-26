"use client";

import { useEffect } from "react";

/**
 * Keeps the screen on while `active` (e.g. during a call, so the phone does not lock mid-call).
 * Browsers drop the lock when the page is hidden, so it is taken again when the page is shown.
 * Without the Screen Wake Lock API (or if the browser refuses), nothing happens.
 */
export function useWakeLock(active: boolean): void {
  useEffect(() => {
    if (!active || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    let cancelled = false;

    async function acquire() {
      if (document.visibilityState !== "visible" || (lock && !lock.released)) return;
      try {
        const next = await navigator.wakeLock.request("screen");
        if (cancelled) await next.release();
        else lock = next;
      } catch {
        // Refused (battery saver, permissions policy): the screen may lock as usual.
      }
    }

    const onVisibility = () => void acquire();
    void acquire();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onVisibility);
      void lock?.release();
    };
  }, [active]);
}
