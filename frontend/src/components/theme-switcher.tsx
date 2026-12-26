"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useState } from "react";

import { cx } from "@/components/ui";
import { parseTheme, type Theme, THEME_COOKIE } from "@/lib/theme";

const OPTIONS: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "system", label: "System", icon: Monitor },
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
];

function currentTheme(): Theme {
  return parseTheme(document.documentElement.dataset.theme);
}

/** Applies the theme at once and remembers it for a year (the root layout reads the cookie). */
function applyTheme(theme: Theme) {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
  const secure = location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${THEME_COOKIE}=${theme}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
}

export function ThemeSwitcher({ className }: { className?: string }) {
  // The shell renders on the client only, so the document is available here.
  const [theme, setTheme] = useState<Theme>(currentTheme);
  return (
    <div role="radiogroup" aria-label="Theme" className={cx("flex rounded-control bg-subtle p-0.5", className)}>
      {OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={theme === value}
          title={label}
          onClick={() => {
            applyTheme(value);
            setTheme(value);
          }}
          className={cx(
            "flex flex-1 items-center justify-center gap-1.5 rounded-[5px] px-2 py-1.5 text-xs font-medium",
            theme === value ? "bg-surface text-ink shadow-card" : "text-ink-3 hover:text-ink",
          )}
        >
          <Icon className="size-3.5" aria-hidden />
          {label}
        </button>
      ))}
    </div>
  );
}
