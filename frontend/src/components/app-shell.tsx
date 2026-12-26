"use client";

import { useConnectionState } from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import { BarChart3, LogOut, Mic, PanelLeftClose, PanelLeftOpen, PhoneCall, Sparkles, Users } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { cx } from "@/components/ui";
import { useCall } from "@/features/console/call-provider";
import { PRODUCT_NAME } from "@/lib/brand";
import { formatClock } from "@/lib/format";

type NavItem = { href: string; label: string; icon: typeof Mic };
type NavGroup = { title: string; items: NavItem[]; adminOnly?: boolean };

const NAV: NavGroup[] = [
  { title: "Agent", items: [{ href: "/console", label: "Voice Console", icon: Mic }] },
  { title: "Data & logs", items: [{ href: "/calls", label: "Call History", icon: PhoneCall }] },
  { title: "Monitor", items: [{ href: "/analytics", label: "Analytics", icon: BarChart3 }] },
  { title: "Admin", items: [{ href: "/users", label: "Users", icon: Users }], adminOnly: true },
];

const SIDEBAR_KEY = "vp.sidebar-collapsed";

function pageTitle(pathname: string): string {
  if (pathname.startsWith("/calls/")) return "Call Details";
  for (const group of NAV) {
    for (const item of group.items) if (pathname === item.href) return item.label;
  }
  return PRODUCT_NAME;
}

function CallStatusPill() {
  const { phase, startedAt } = useCall();
  const connection = useConnectionState();
  const [now, setNow] = useState(() => Date.now());
  const live = phase === "live" && connection === ConnectionState.Connected;

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [live]);

  const connecting = phase === "starting" || (phase === "live" && !live);
  const label = live
    ? `Live · ${formatClock(startedAt ? now - startedAt : 0)}`
    : connecting
      ? "Connecting"
      : "Standby";
  return (
    <Link
      href="/console"
      className={cx(
        "flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium",
        live ? "border-good-line bg-good-subtle text-good" : "border-line bg-surface text-ink-2",
      )}
    >
      <span
        className={cx(
          "size-2 rounded-full",
          live ? "animate-pulse bg-good" : connecting ? "bg-warn" : "bg-ink-4",
        )}
      />
      {label}
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { user, isAdmin, signOut } = useAuth();
  // The shell only renders on the client (after the session check), so localStorage is safe here.
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(SIDEBAR_KEY) === "1");
  const [mobileOpen, setMobileOpen] = useState(false);

  function toggleSidebar() {
    if (window.matchMedia("(max-width: 1023px)").matches) {
      setMobileOpen((open) => !open);
      return;
    }
    setCollapsed((value) => {
      localStorage.setItem(SIDEBAR_KEY, value ? "0" : "1");
      return !value;
    });
  }

  const sidebar = (
    <aside
      aria-label="Primary"
      className="flex h-full w-64 flex-col border-r border-line bg-[#fafafc]"
    >
      <div className="flex items-center gap-2.5 px-5 pt-5 pb-6">
        <span className="flex size-8 items-center justify-center rounded-[9px] bg-ink text-white">
          <Sparkles className="size-4" aria-hidden />
        </span>
        <span className="text-[17px] font-semibold tracking-tight">{PRODUCT_NAME}</span>
      </div>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3">
        {NAV.filter((group) => isAdmin || !group.adminOnly).map((group) => (
          <div key={group.title}>
            <p className="mb-2 px-3 text-[11px] font-semibold tracking-[0.08em] text-ink-3 uppercase">
              {group.title}
            </p>
            {group.items.map(({ href, label, icon: Icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={() => setMobileOpen(false)}
                  aria-current={active ? "page" : undefined}
                  className={cx(
                    "flex items-center gap-3 rounded-control px-3 py-2.5 text-sm",
                    active ? "bg-hover font-semibold text-ink" : "text-ink-2 hover:bg-hover/70",
                  )}
                >
                  <Icon className={cx("size-4", active ? "text-accent" : "text-ink-3")} aria-hidden />
                  {label}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="border-t border-line px-5 py-4">
        <p className="truncate text-sm font-medium">{user.display_name ?? user.email}</p>
        <p className="text-xs text-ink-3 capitalize">{user.role}</p>
        <button
          type="button"
          onClick={() => void signOut()}
          className="mt-2 flex items-center gap-1.5 text-xs font-medium text-ink-3 hover:text-ink"
        >
          <LogOut className="size-3.5" aria-hidden /> Sign out
        </button>
      </div>
    </aside>
  );

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Desktop sidebar */}
      <div className={cx("hidden shrink-0 lg:block", collapsed && "lg:hidden")}>{sidebar}</div>
      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button
            type="button"
            aria-label="Close navigation"
            className="absolute inset-0 bg-black/25"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative h-full w-64 shadow-xl">{sidebar}</div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-15 shrink-0 items-center justify-between gap-4 border-b border-line bg-surface px-5">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label="Toggle navigation"
              className="flex size-9 items-center justify-center rounded-control border border-line text-ink-2 hover:bg-hover"
            >
              {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
            </button>
            <span className="flex items-center gap-2 text-[15px] font-semibold">
              <Sparkles className="size-4 text-accent" aria-hidden />
              {pageTitle(pathname)}
            </span>
          </div>
          <CallStatusPill />
        </header>
        <main className="min-h-0 flex-1 overflow-y-auto px-5 py-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}
