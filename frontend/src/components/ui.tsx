import { Search } from "lucide-react";
import Link from "next/link";
import type { ButtonHTMLAttributes, ReactNode } from "react";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

type ButtonVariant = "primary" | "accent" | "secondary" | "danger" | "ghost";

const buttonStyles: Record<ButtonVariant, string> = {
  primary: "bg-ink text-on-ink hover:bg-ink-2 disabled:bg-ink-4",
  accent: "bg-accent-fill text-white hover:bg-accent-fill-hover disabled:opacity-50",
  secondary:
    "bg-surface text-ink border border-line-strong hover:bg-hover disabled:text-ink-4 disabled:hover:bg-surface",
  danger: "bg-bad-fill text-white hover:opacity-90 disabled:opacity-50",
  ghost: "text-ink-2 hover:bg-hover disabled:text-ink-4",
};

export function Button({
  variant = "primary",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  return (
    <button
      type="button"
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-control px-3.5 py-2 text-sm font-medium whitespace-nowrap",
        "transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
        "disabled:cursor-not-allowed",
        buttonStyles[variant],
        className,
      )}
      {...props}
    />
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-card border border-line bg-surface shadow-card", className)}>
      {children}
    </section>
  );
}

export function CardHeader({ title, action }: { title: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-3.5">
      <h2 className="text-[15px] font-semibold text-ink">{title}</h2>
      {action}
    </div>
  );
}

export type Tone = "neutral" | "good" | "warn" | "bad" | "accent";

const toneStyles: Record<Tone, string> = {
  neutral: "bg-subtle text-ink-2 border-line",
  good: "bg-good-subtle text-good border-good-line",
  warn: "bg-warn-subtle text-warn border-warn-line",
  bad: "bg-bad-subtle text-bad border-bad-line",
  accent: "bg-accent-subtle text-accent border-accent-line",
};

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        toneStyles[tone],
      )}
    >
      {children}
    </span>
  );
}

const valueTones: Record<string, Tone> = {
  completed: "good",
  resolved: "good",
  positive: "good",
  satisfied: "good",
  in_progress: "accent",
  pending: "accent",
  running: "accent",
  partially_resolved: "warn",
  abandoned: "warn",
  failed: "bad",
  unresolved: "bad",
  negative: "bad",
  dissatisfied: "bad",
};

/** A badge for an enum value from the API. Renders "—" for missing values (never a guess). */
export function StatusBadge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-ink-4">—</span>;
  const label = value.replaceAll("_", " ");
  return <Badge tone={valueTones[value] ?? "neutral"}>{label.charAt(0).toUpperCase() + label.slice(1)}</Badge>;
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 py-10 text-sm text-ink-3">
      <span className="size-4 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
      {label}…
    </div>
  );
}

export function ErrorNotice({
  error,
  onRetry,
  onDismiss,
}: {
  error: Error;
  onRetry?: () => void;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-center justify-between gap-4 rounded-control border border-bad-line bg-bad-subtle px-4 py-3 text-sm text-bad"
    >
      <span>{error.message}</span>
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          Retry
        </Button>
      )}
      {onDismiss && (
        <Button variant="ghost" onClick={onDismiss}>
          Dismiss
        </Button>
      )}
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
  actionsBelow = false,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  /** Phones: put the actions on their own row under the description (for wide controls). */
  actionsBelow?: boolean;
}) {
  // Phones show the page title in the top bar: the heading stays for screen readers only.
  return (
    <header
      className={cx(
        "mb-4 flex items-start justify-between gap-3 lg:mb-6 lg:flex-row lg:flex-wrap lg:items-end lg:gap-4",
        actionsBelow && "flex-col items-stretch",
      )}
    >
      <div className="min-w-0">
        <h1 className="text-[26px] leading-tight font-semibold tracking-tight text-ink max-lg:sr-only">{title}</h1>
        {description && <p className="text-sm text-ink-3 lg:mt-1">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export const inputClass =
  "block w-full rounded-control border border-line-strong bg-surface px-3 py-2 text-sm text-ink " +
  "placeholder:text-ink-4 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none " +
  "disabled:bg-subtle disabled:text-ink-4";

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      {icon && <div className="text-ink-4">{icon}</div>}
      <p className="text-[15px] font-medium text-ink">{title}</p>
      {children && <div className="max-w-md text-sm text-ink-3">{children}</div>}
    </div>
  );
}

/**
 * Keeps a form's save action in reach while scrolling a long form (above the tab bar on phones).
 * `phonesOnly`: wide screens use the form's own buttons instead.
 */
export function SaveBar({
  message,
  children,
  phonesOnly = false,
}: {
  message?: ReactNode;
  children: ReactNode;
  phonesOnly?: boolean;
}) {
  return (
    // The page's bottom padding already clears the tab bar, and sticky offsets count from it.
    <div
      className={cx(
        "sticky bottom-0 z-20 mt-4 flex items-center gap-3 rounded-card border border-line bg-surface/95 p-3 shadow-popover backdrop-blur",
        phonesOnly && "lg:hidden",
      )}
    >
      {message && <p className="min-w-0 flex-1 text-sm text-ink-2">{message}</p>}
      <div className={cx("flex shrink-0 gap-2", !message && "flex-1")}>{children}</div>
    </div>
  );
}

/** Phones only: see SaveBar. */
export function MobileSaveBar({ message, children }: { message?: ReactNode; children: ReactNode }) {
  return (
    <SaveBar message={message} phonesOnly>
      {children}
    </SaveBar>
  );
}

/**
 * Rows of a table that open an item: the row is highlighted on hover, and the item's name is a
 * link stretched over the whole row (Ctrl/middle-click and the keyboard work as for any link).
 * Controls inside the row stay usable above it: give them `relative z-10`.
 */
export const linkRowClass =
  "relative cursor-pointer transition-colors hover:bg-subtle has-[a[data-row-link]:focus-visible]:bg-subtle";

export function RowLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  return (
    <Link
      href={href}
      data-row-link
      className={cx("after:absolute after:inset-0 focus-visible:outline-none", className)}
    >
      {children}
    </Link>
  );
}

/** A search box for filtering a list as you type. */
export function SearchInput({
  value,
  onChange,
  placeholder,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <div className="relative w-full lg:w-64">
      <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-4" aria-hidden />
      <input
        type="search"
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        enterKeyHint="search"
        className={cx(inputClass, "pl-9")}
      />
    </div>
  );
}

/** Placeholder rows in the shape of a list while it loads (instead of a spinner). */
export function ListSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="divide-y divide-line">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-3.5">
          <span className="h-3.5 w-1/3 animate-pulse rounded bg-subtle" />
          <span className="h-3.5 w-1/4 animate-pulse rounded bg-subtle" />
          <span className="ml-auto h-3.5 w-24 animate-pulse rounded bg-subtle" />
        </div>
      ))}
    </div>
  );
}
