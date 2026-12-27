"use client";

import { parseTheme, type Theme, THEME_COOKIE } from "@/lib/theme";

const THEME_EVENT = "vp-theme-change";

export function currentTheme(): Theme {
  return parseTheme(document.documentElement.dataset.theme);
}

/** Applies the theme at once, remembers it for a year (the root layout reads the cookie) and
 * tells every theme control on the page. */
export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
  const secure = location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${THEME_COOKIE}=${theme}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
  window.dispatchEvent(new Event(THEME_EVENT));
}

export function onThemeChange(listener: () => void): () => void {
  window.addEventListener(THEME_EVENT, listener);
  return () => window.removeEventListener(THEME_EVENT, listener);
}
