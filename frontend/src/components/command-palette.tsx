"use client";

import { Bot, CornerDownLeft, type LucideIcon, Moon, PhoneCall, Plus, Search, Sun, Wrench } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { cx } from "@/components/ui";
import { api, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { applyTheme } from "@/lib/theme-client";

export type PaletteLink = { label: string; href: string; icon: LucideIcon };

type Command = {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  run: () => void;
};

/** Items loaded when the palette opens: agents, tools and recent calls (by summary or ID). */
type Loaded = { agents: Command[]; tools: Command[]; calls: Command[] };

function matches(command: Command, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return `${command.label} ${command.hint ?? ""}`.toLowerCase().includes(q);
}

/**
 * Ctrl+K (⌘K on Apple): jump to any page, agent, tool or recent call, or run a common action, by
 * typing. Built on <dialog>; arrows move, Enter runs, Escape closes.
 */
export function CommandPalette({
  open,
  onClose,
  pages,
  canManage,
}: {
  open: boolean;
  onClose: () => void;
  pages: PaletteLink[];
  canManage: boolean;
}) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const go = (href: string) => () => {
      onClose();
      router.push(href);
    };
    void (async () => {
      const [agents, tools, calls] = await Promise.all([
        api.GET("/api/agents").then(unwrap),
        api.GET("/api/tools").then(unwrap),
        api.GET("/api/calls", { params: { query: { limit: 10 } } }).then(unwrap),
      ]).catch(() => [[], [], { items: [] }] as const);
      if (cancelled) return;
      setLoaded({
        agents: agents.map((a) => ({ id: `agent:${a.id}`, group: "Agents", label: a.name, icon: Bot, run: go(`/agents/${a.id}`) })),
        tools: tools.map((t) => ({
          id: `tool:${t.id}`,
          group: "Tools",
          label: t.name,
          hint: t.spec.description,
          icon: Wrench,
          run: go(`/tools/${t.id}`),
        })),
        calls: calls.items.map((c) => ({
          id: `call:${c.id}`,
          group: "Recent calls",
          label: c.summary ?? `Call ${c.id.slice(0, 8)}`,
          hint: `${c.id.slice(0, 8)} · ${formatDateTime(c.started_at ?? c.created_at)}`,
          icon: PhoneCall,
          run: go(`/calls/${c.id}`),
        })),
      });
    })();
    return () => {
      cancelled = true;
    };
  }, [open, onClose, router]);

  const commands = useMemo(() => {
    const go = (href: string) => () => {
      onClose();
      router.push(href);
    };
    const actions: Command[] = [
      ...(canManage
        ? [
            { id: "new-agent", group: "Actions", label: "New agent", icon: Plus, run: go("/agents/new") },
            { id: "new-tool", group: "Actions", label: "New tool", icon: Plus, run: go("/tools/new") },
          ]
        : []),
      {
        id: "theme-light",
        group: "Actions",
        label: "Switch to light theme",
        icon: Sun,
        run: () => {
          applyTheme("light");
          onClose();
        },
      },
      {
        id: "theme-dark",
        group: "Actions",
        label: "Switch to dark theme",
        icon: Moon,
        run: () => {
          applyTheme("dark");
          onClose();
        },
      },
    ];
    const pageCommands: Command[] = pages.map((p) => ({
      id: `page:${p.href}`,
      group: "Pages",
      label: p.label,
      icon: p.icon,
      run: go(p.href),
    }));
    const all: Command[] = [...pageCommands, ...actions, ...(loaded?.agents ?? []), ...(loaded?.tools ?? []), ...(loaded?.calls ?? [])];
    return all.filter((command) => matches(command, query));
  }, [pages, canManage, loaded, query, onClose, router]);

  const selected = Math.min(active, Math.max(commands.length - 1, 0));

  useEffect(() => {
    dialog.current?.querySelector(`[data-index="${selected}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((selected + step + commands.length) % Math.max(commands.length, 1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      commands[selected]?.run();
    }
  }

  let lastGroup = "";
  return (
    <dialog
      ref={dialog}
      aria-label="Command palette"
      onClose={() => {
        setQuery("");
        setActive(0);
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="mx-auto mt-[12vh] w-[calc(100%-2rem)] max-w-xl rounded-card border border-line bg-surface p-0 text-ink shadow-popover backdrop:bg-black/30"
    >
      <div className="flex items-center gap-2.5 border-b border-line px-4">
        <Search className="size-4 shrink-0 text-ink-4" aria-hidden />
        <input
          autoFocus
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          placeholder="Search pages, agents, tools and recent calls…"
          aria-label="Search"
          aria-controls="palette-results"
          aria-activedescendant={commands[selected] ? `palette-${selected}` : undefined}
          className="h-12 min-w-0 flex-1 bg-transparent text-[15px] placeholder:text-ink-4 focus:outline-none"
        />
        <kbd className="rounded border border-line px-1.5 py-0.5 font-sans text-[11px] text-ink-3">Esc</kbd>
      </div>
      <ul id="palette-results" role="listbox" className="max-h-[50vh] overflow-y-auto p-1.5">
        {commands.length === 0 && <li className="px-3 py-6 text-center text-sm text-ink-3">No results</li>}
        {commands.map((command, index) => {
          const heading = command.group !== lastGroup ? command.group : null;
          lastGroup = command.group;
          const Icon = command.icon;
          return (
            <li key={command.id} role="presentation">
              {heading && <p className="px-2.5 pt-2.5 pb-1 text-xs font-medium text-ink-4">{heading}</p>}
              <button
                id={`palette-${index}`}
                type="button"
                role="option"
                aria-selected={index === selected}
                data-index={index}
                tabIndex={-1}
                onMouseMove={() => setActive(index)}
                onClick={command.run}
                className={cx(
                  "flex w-full items-center gap-3 rounded-[6px] px-2.5 py-2 text-left text-sm",
                  index === selected ? "bg-hover text-ink" : "text-ink-2",
                )}
              >
                <Icon className="size-4 shrink-0 text-ink-3" aria-hidden />
                <span className="min-w-0 flex-1 truncate">
                  {command.label}
                  {command.hint && <span className="ml-2 text-xs text-ink-4">{command.hint}</span>}
                </span>
                {index === selected && <CornerDownLeft className="size-3.5 shrink-0 text-ink-4" aria-hidden />}
              </button>
            </li>
          );
        })}
      </ul>
    </dialog>
  );
}
