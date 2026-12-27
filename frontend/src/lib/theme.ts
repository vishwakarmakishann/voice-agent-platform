/** The colour theme: follow the system, or a fixed choice stored in a cookie (read by the root
 * layout, so the first paint already has the right theme). */
export const THEMES = ["system", "light", "dark"] as const;
export type Theme = (typeof THEMES)[number];
export const THEME_COOKIE = "vp_theme";

export function parseTheme(value: string | undefined): Theme {
  return THEMES.find((theme) => theme === value) ?? "system";
}
