"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";

import { cx } from "@/components/ui";
import type { Theme } from "@/lib/theme";
import { applyTheme, currentTheme, onThemeChange } from "@/lib/theme-client";

const OPTIONS: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "system", label: "System", icon: Monitor },
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
];

export function ThemeSwitcher({ className }: { className?: string }) {
  const theme = useSyncExternalStore(onThemeChange, currentTheme, (): Theme => "system");
  return (
    <div role="radiogroup" aria-label="Theme" className={cx("flex rounded-control bg-subtle p-0.5", className)}>
      {OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={theme === value}
          title={label}
          onClick={() => applyTheme(value)}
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
