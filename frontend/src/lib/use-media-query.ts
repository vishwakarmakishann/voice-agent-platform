"use client";

import { useSyncExternalStore } from "react";

/** Whether the media query matches, kept up to date (e.g. on rotation). */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", onChange);
      return () => list.removeEventListener("change", onChange);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

/** The `lg` breakpoint: from here the desktop layout (sidebar, tables) is used. */
export const DESKTOP_QUERY = "(min-width: 1024px)";
