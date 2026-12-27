import type { ReactNode } from "react";

/** A titled group of fields in a long form card; `id` makes it a link target (section menus). */
export function Section({
  id,
  title,
  description,
  children,
}: {
  id?: string;
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <fieldset id={id} className="scroll-mt-4 space-y-3 border-t border-line px-5 py-5 first:border-t-0">
      <legend className="sr-only">{title}</legend>
      <div>
        <h3 className="text-[15px] font-semibold text-ink">{title}</h3>
        {description && <p className="text-xs text-ink-3">{description}</p>}
      </div>
      {children}
    </fieldset>
  );
}

export function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-ink-2">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-ink-3">{hint}</p>}
    </div>
  );
}
