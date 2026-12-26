"use client";

import { useConnectionState } from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import {
  BarChart3,
  Bot,
  Building2,
  KeyRound,
  LogOut,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  PhoneCall,
  Sparkles,
  UserCog,
  Users,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { cx, EmptyState, inputClass } from "@/components/ui";
import { useCall } from "@/features/console/call-provider";
import { PRODUCT_NAME } from "@/lib/brand";
import { formatClock, humanize } from "@/lib/format";

type NavItem = { href: string; label: string; icon: typeof Mic };
/** Who sees a group: members of the active organization, its owners and admins, or platform admins. */
type Audience = "member" | "manager" | "platform";
type NavGroup = { title: string; items: NavItem[]; audience: Audience };

const NAV: NavGroup[] = [
  {
    title: "Agent",
    audience: "member",
    items: [
      { href: "/console", label: "Voice Console", icon: Mic },
      { href: "/agents", label: "Agents", icon: Bot },
      { href: "/tools", label: "Tools", icon: Wrench },
    ],
  },
  {
    title: "Data & logs",
    audience: "member",
    items: [{ href: "/calls", label: "Call History", icon: PhoneCall }],
  },
  { title: "Monitor", audience: "member", items: [{ href: "/analytics", label: "Analytics", icon: BarChart3 }] },
  { title: "Organization", audience: "manager", items: [{ href: "/members", label: "Members", icon: Users }] },
  {
    title: "Platform",
    audience: "platform",
    items: [
      { href: "/organizations", label: "Organizations", icon: Building2 },
      { href: "/accounts", label: "Accounts", icon: UserCog },
    ],
  },
];

/** Pages that show an organization's data, so they need an active organization. */
const ORGANIZATION_PAGES = ["/console", "/agents", "/tools", "/calls", "/analytics", "/members"];

const SIDEBAR_KEY = "vp.sidebar-collapsed";

function pageTitle(pathname: string): string {
  if (pathname.startsWith("/calls/")) return "Call Details";
  if (pathname === "/agents/new") return "New agent";
  if (pathname.startsWith("/agents/")) return "Agent";
  if (pathname === "/tools/new") return "New tool";
  if (pathname.startsWith("/tools/")) return "Tool";
  if (pathname === "/account") return "Account";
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

/** Shows the active organization; with several memberships, switches between them. */
function OrganizationSwitcher() {
  const { user, membership, switchOrganization } = useAuth();
  const { phase } = useCall();
  const [error, setError] = useState<string>();
  if (user.organizations.length === 0) return null;
  // Switching mid-call would show the call under another organization's pages.
  const inCall = phase === "starting" || phase === "live";

  async function onChange(organizationId: string) {
    setError(undefined);
    try {
      await switchOrganization(organizationId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not switch organization");
    }
  }

  return (
    <div className="px-3 pb-5">
      <label htmlFor="organization" className="mb-1 block px-1 text-[11px] font-semibold tracking-[0.08em] text-ink-3 uppercase">
        Organization
      </label>
      {user.organizations.length === 1 && membership ? (
        <p className="truncate rounded-control border border-line bg-surface px-3 py-2 text-sm font-medium">
          {membership.organization.name}
        </p>
      ) : (
        <select
          id="organization"
          value={membership?.organization.id ?? ""}
          disabled={inCall}
          title={inCall ? "End the call to switch organization" : undefined}
          onChange={(e) => void onChange(e.target.value)}
          className={inputClass}
        >
          {!membership && (
            <option value="" disabled>
              Choose an organization
            </option>
          )}
          {user.organizations.map((m) => (
            <option key={m.organization.id} value={m.organization.id}>
              {m.organization.name}
            </option>
          ))}
        </select>
      )}
      {error && (
        <p role="alert" className="mt-1 px-1 text-xs text-bad">
          {error}
        </p>
      )}
    </div>
  );
}

function NoOrganization() {
  const { user } = useAuth();
  return (
    <EmptyState icon={<Building2 className="size-8" aria-hidden />} title="No organization selected">
      {user.organizations.length > 0
        ? "Choose an organization in the sidebar to see its calls."
        : user.is_platform_admin
          ? (
            <>
              You are not a member of any organization. Create one, or add yourself to one, on the{" "}
              <Link href="/organizations" className="font-medium text-accent hover:underline">
                Organizations
              </Link>{" "}
              page.
            </>
          )
          : "You are not a member of any organization yet. Ask an organization admin to add you."}
    </EmptyState>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { user, membership, canManage, signOut } = useAuth();
  const visible = (audience: Audience) =>
    audience === "platform" ? user.is_platform_admin : audience === "manager" ? canManage : Boolean(membership);
  const needsOrganization = ORGANIZATION_PAGES.some((page) => pathname === page || pathname.startsWith(`${page}/`));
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
      <OrganizationSwitcher />
      <nav className="flex-1 space-y-6 overflow-y-auto px-3">
        {NAV.filter((group) => visible(group.audience)).map((group) => (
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
        <p className="text-xs text-ink-3">
          {membership ? humanize(membership.role) : "No organization"}
          {user.is_platform_admin && " · Platform admin"}
        </p>
        <div className="mt-2 flex items-center gap-4">
          <Link
            href="/account"
            onClick={() => setMobileOpen(false)}
            className="flex items-center gap-1.5 text-xs font-medium text-ink-3 hover:text-ink"
          >
            <KeyRound className="size-3.5" aria-hidden /> Account
          </Link>
          <button
            type="button"
            onClick={() => void signOut()}
            className="flex items-center gap-1.5 text-xs font-medium text-ink-3 hover:text-ink"
          >
            <LogOut className="size-3.5" aria-hidden /> Sign out
          </button>
        </div>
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
        {/* Keyed by organization: switching remounts the page, so nothing of the previous one stays. */}
        <main key={membership?.organization.id ?? "none"} className="min-h-0 flex-1 overflow-y-auto px-5 py-6 lg:px-8">
          {needsOrganization && !membership ? <NoOrganization /> : children}
        </main>
      </div>
    </div>
  );
}
