"use client";

import { useConnectionState } from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import {
  BarChart3,
  Bot,
  Building2,
  ChevronRight,
  Ellipsis,
  KeyRound,
  LogOut,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  PhoneCall,
  Search,
  UserCog,
  Users,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { CommandPalette } from "@/components/command-palette";
import { Logo } from "@/components/logo";
import { usePageTitle } from "@/components/page-title";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { cx, EmptyState, inputClass } from "@/components/ui";
import { useCall } from "@/features/console/call-provider";
import { PRODUCT_NAME } from "@/lib/brand";
import { formatClock, humanize } from "@/lib/format";

/** `short`: the label in the phone tab bar, where space is tight. */
type NavItem = { href: string; label: string; short?: string; icon: typeof Mic };
/** Who sees a group: members of the active organization, its owners and admins, or platform admins. */
type Audience = "member" | "manager" | "platform";
type NavGroup = { title: string; items: NavItem[]; audience: Audience };

const NAV: NavGroup[] = [
  {
    title: "Agent",
    audience: "member",
    items: [
      { href: "/console", label: "Voice Console", short: "Console", icon: Mic },
      { href: "/agents", label: "Agents", icon: Bot },
      { href: "/tools", label: "Tools", icon: Wrench },
    ],
  },
  {
    title: "Data & logs",
    audience: "member",
    items: [{ href: "/calls", label: "Call History", short: "Calls", icon: PhoneCall }],
  },
  { title: "Monitor", audience: "member", items: [{ href: "/analytics", label: "Analytics", icon: BarChart3 }] },
  { title: "Settings", audience: "manager", items: [{ href: "/members", label: "Members", icon: Users }] },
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

/** On phones, the bottom tab bar: the pages used most; everything else is under "More". */
const MOBILE_TABS = ["/console", "/calls", "/agents"];

function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The navigation groups the signed-in user may see. */
function useNavGroups(): NavGroup[] {
  const { user, membership, canManage } = useAuth();
  const visible = (audience: Audience) =>
    audience === "platform" ? user.is_platform_admin : audience === "manager" ? canManage : Boolean(membership);
  return NAV.filter((group) => visible(group.audience));
}

function pageTitle(pathname: string): string {
  if (pathname.startsWith("/calls/")) return "Call Details";
  if (pathname === "/agents/new") return "New agent";
  if (pathname.startsWith("/agents/")) return "Agent";
  if (pathname === "/tools/new") return "New tool";
  if (pathname.startsWith("/tools/")) return "Tool";
  if (pathname === "/account") return "Account";
  if (pathname === "/more") return "More";
  for (const group of NAV) {
    for (const item of group.items) if (pathname === item.href) return item.label;
  }
  return PRODUCT_NAME;
}

/** Desktop top bar: where you are, e.g. "Agent / Agents" or "Agents / Agent" (with a link back). */
function Breadcrumbs({ pathname }: { pathname: string }) {
  const groups = useNavGroups();
  // A detail page names what it shows, e.g. "Agents / Inventory agent".
  const named = usePageTitle();
  for (const group of groups) {
    for (const item of group.items) {
      if (pathname === item.href) {
        return (
          <ol className="flex min-w-0 items-center gap-1.5 text-sm">
            <li className="text-ink-3">{group.title}</li>
            <li aria-hidden className="text-ink-4">/</li>
            <li className="truncate font-medium text-ink" aria-current="page">
              {item.label}
            </li>
          </ol>
        );
      }
      if (pathname.startsWith(`${item.href}/`)) {
        return (
          <ol className="flex min-w-0 items-center gap-1.5 text-sm">
            <li>
              <Link href={item.href} className="text-ink-3 hover:text-ink">
                {item.label}
              </Link>
            </li>
            <li aria-hidden className="text-ink-4">/</li>
            <li className="truncate font-medium text-ink" aria-current="page">
              {named ?? pageTitle(pathname)}
            </li>
          </ol>
        );
      }
    }
  }
  return <span className="truncate text-sm font-medium text-ink">{pageTitle(pathname)}</span>;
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
function OrganizationSwitcher({ className = "px-3 pb-5" }: { className?: string }) {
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
    <div className={className}>
      <label htmlFor="organization" className="mb-1 block px-1 text-xs font-medium text-ink-4">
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

/** Phones: the main pages as tabs at the bottom of the screen, within thumb reach. */
function TabBar() {
  const pathname = usePathname();
  const groups = useNavGroups();
  const items = groups.flatMap((group) => group.items);
  const tabs = MOBILE_TABS.map((href) => items.find((item) => item.href === href)).filter(
    (item): item is NavItem => item !== undefined,
  );
  const moreActive = !tabs.some((tab) => isActive(pathname, tab.href));
  const tabClass = (active: boolean) =>
    cx(
      "flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-medium",
      active ? "text-accent" : "text-ink-3",
    );
  return (
    <nav
      aria-label="Primary"
      className="fixed inset-x-0 bottom-0 z-30 flex border-t border-line bg-surface/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden"
    >
      {tabs.map(({ href, label, short, icon: Icon }) => {
        const active = isActive(pathname, href);
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined} className={tabClass(active)}>
            <Icon className="size-[22px]" aria-hidden />
            {short ?? label}
          </Link>
        );
      })}
      <Link href="/more" aria-current={moreActive ? "page" : undefined} className={tabClass(moreActive)}>
        <Ellipsis className="size-[22px]" aria-hidden />
        More
      </Link>
    </nav>
  );
}

/** Phones: everything not in the tab bar, plus the organization and the account. */
export function MoreMenu() {
  const pathname = usePathname();
  const { user, membership, signOut } = useAuth();
  const groups = useNavGroups()
    .map((group) => ({ ...group, items: group.items.filter((item) => !MOBILE_TABS.includes(item.href)) }))
    .filter((group) => group.items.length > 0);
  const row = "flex min-h-12 items-center gap-3 px-4 text-[15px] text-ink";
  return (
    <div className="mx-auto max-w-lg space-y-5">
      <div className="flex items-center gap-3 px-1">
        <span className="flex size-11 items-center justify-center rounded-full bg-ink text-base font-semibold text-on-ink">
          {(user.display_name ?? user.email).slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0">
          <p className="truncate font-semibold">{user.display_name ?? user.email}</p>
          <p className="text-sm text-ink-3">
            {membership ? humanize(membership.role) : "No organization"}
            {user.is_platform_admin && " · Platform admin"}
          </p>
        </div>
      </div>
      <OrganizationSwitcher className="" />
      {groups.map((group) => (
        <section key={group.title}>
          <h2 className="mb-2 px-1 text-xs font-medium text-ink-4">{group.title}</h2>
          <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-surface">
            {group.items.map(({ href, label, icon: Icon }) => (
              <li key={href}>
                <Link href={href} aria-current={isActive(pathname, href) ? "page" : undefined} className={row}>
                  <Icon className="size-5 text-ink-3" aria-hidden />
                  <span className="flex-1">{label}</span>
                  <ChevronRight className="size-4 text-ink-4" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section>
        <h2 className="mb-2 px-1 text-xs font-medium text-ink-4">Appearance</h2>
        <ThemeSwitcher className="border border-line" />
      </section>
      <ul className="divide-y divide-line overflow-hidden rounded-card border border-line bg-surface">
        <li>
          <Link href="/account" className={row}>
            <KeyRound className="size-5 text-ink-3" aria-hidden />
            <span className="flex-1">Account</span>
            <ChevronRight className="size-4 text-ink-4" aria-hidden />
          </Link>
        </li>
        <li>
          <button type="button" onClick={() => void signOut()} className={cx(row, "w-full text-bad")}>
            <LogOut className="size-5" aria-hidden />
            Sign out
          </button>
        </li>
      </ul>
    </div>
  );
}

/** Search button in the top bar; Ctrl+K / ⌘K opens the same palette from anywhere. */
function PaletteButton({ onOpen }: { onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="hidden h-8 w-64 items-center gap-2 rounded-control border border-line bg-subtle px-2.5 text-sm text-ink-4 hover:border-line-strong lg:flex"
    >
      <Search className="size-4" aria-hidden />
      <span className="flex-1 text-left">Search or jump to…</span>
      {/* The shell renders on the client only, so the platform is known here. */}
      <kbd className="rounded border border-line bg-surface px-1.5 font-sans text-[11px] text-ink-3">
        {/Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘K" : "Ctrl K"}
      </kbd>
    </button>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { user, membership, signOut, canManage } = useAuth();
  const groups = useNavGroups();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const closePalette = useCallback(() => setPaletteOpen(false), []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const needsOrganization = ORGANIZATION_PAGES.some((page) => isActive(pathname, page));
  // The shell only renders on the client (after the session check), so localStorage is safe here.
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(SIDEBAR_KEY) === "1");

  function toggleSidebar() {
    setCollapsed((value) => {
      localStorage.setItem(SIDEBAR_KEY, value ? "0" : "1");
      return !value;
    });
  }

  const initials = (user.display_name ?? user.email).slice(0, 1).toUpperCase();
  const sidebar = (
    <aside aria-label="Primary" className="flex h-full w-60 flex-col border-r border-line bg-sidebar">
      <div className="px-4 pt-4 pb-5">
        <Link href="/console" className="rounded-control focus-visible:outline-2 focus-visible:outline-accent">
          <Logo />
        </Link>
      </div>
      <OrganizationSwitcher className="px-3 pb-4" />
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4">
        {groups.map((group) => (
          <div key={group.title}>
            <p className="mb-1 px-2.5 text-xs font-medium text-ink-4">{group.title}</p>
            <ul className="space-y-px">
              {group.items.map(({ href, label, icon: Icon }) => {
                const active = isActive(pathname, href);
                return (
                  <li key={href}>
                    <Link
                      href={href}
                      aria-current={active ? "page" : undefined}
                      className={cx(
                        "flex h-8 items-center gap-2.5 rounded-control px-2.5 text-[13.5px]",
                        active
                          ? "bg-surface font-medium text-ink shadow-card ring-1 ring-line"
                          : "text-ink-2 hover:bg-hover hover:text-ink",
                      )}
                    >
                      <Icon className={cx("size-4 shrink-0", active ? "text-ink" : "text-ink-3")} aria-hidden />
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="space-y-3 border-t border-line px-3 py-3">
        <div className="flex items-center gap-2.5 px-1">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-pressed text-xs font-semibold text-ink-2">
            {initials}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-ink">{user.display_name ?? user.email}</p>
            <p className="truncate text-xs text-ink-3">
              {membership ? humanize(membership.role) : "No organization"}
              {user.is_platform_admin && " · Platform admin"}
            </p>
          </div>
          <Link
            href="/account"
            aria-label="Account"
            title="Account"
            className="flex size-8 items-center justify-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
          >
            <KeyRound className="size-4" aria-hidden />
          </Link>
          <button
            type="button"
            onClick={() => void signOut()}
            aria-label="Sign out"
            title="Sign out"
            className="flex size-8 items-center justify-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
          >
            <LogOut className="size-4" aria-hidden />
          </button>
        </div>
        <ThemeSwitcher />
      </div>
    </aside>
  );

  return (
    <div className="flex h-dvh overflow-hidden">
      {/* Wide screens: the sidebar. Phones: the tab bar below. */}
      <div className={cx("hidden shrink-0 lg:block", collapsed && "lg:hidden")}>{sidebar}</div>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex shrink-0 items-center justify-between gap-3 border-b border-line bg-surface px-4 pt-[env(safe-area-inset-top)] lg:px-5">
          <div className="flex h-14 min-w-0 items-center gap-3 lg:h-15">
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label={collapsed ? "Show navigation" : "Hide navigation"}
              className="hidden size-9 items-center justify-center rounded-control border border-line text-ink-2 hover:bg-hover lg:flex"
            >
              {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
            </button>
            <span className="truncate text-[17px] font-semibold lg:hidden">{pageTitle(pathname)}</span>
            <nav aria-label="Breadcrumb" className="hidden min-w-0 lg:block">
              <Breadcrumbs pathname={pathname} />
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <PaletteButton onOpen={() => setPaletteOpen(true)} />
            <CallStatusPill />
          </div>
        </header>
        {/* Keyed by organization: switching remounts the page, so nothing of the previous one stays. */}
        <main
          key={membership?.organization.id ?? "none"}
          className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-4 pt-4 pb-[calc(4.5rem+env(safe-area-inset-bottom))] lg:px-8 lg:py-6"
        >
          {needsOrganization && !membership ? <NoOrganization /> : children}
        </main>
      </div>
      <TabBar />
      <CommandPalette
        open={paletteOpen}
        onClose={closePalette}
        canManage={canManage}
        pages={[
          ...groups.flatMap((group) => group.items),
          { href: "/account", label: "Account", icon: KeyRound },
        ]}
      />
    </div>
  );
}
