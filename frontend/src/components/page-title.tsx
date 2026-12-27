"use client";

import { usePathname } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

type Titles = { title: { path: string; text: string } | null; set: (path: string, text: string | null) => void };

const PageTitleContext = createContext<Titles | null>(null);

/** Lets a detail page name what it shows (e.g. the agent's name) for the breadcrumbs. */
export function PageTitleProvider({ children }: { children: ReactNode }) {
  const [title, setTitle] = useState<Titles["title"]>(null);
  const set = useCallback(
    (path: string, text: string | null) => setTitle(text === null ? null : { path, text }),
    [],
  );
  const value = useMemo(() => ({ title, set }), [title, set]);
  return <PageTitleContext.Provider value={value}>{children}</PageTitleContext.Provider>;
}

/** The title the current page gave itself, if any (ignored once you navigate elsewhere). */
export function usePageTitle(): string | null {
  const context = useContext(PageTitleContext);
  const pathname = usePathname();
  return context?.title?.path === pathname ? context.title.text : null;
}

/** Called by a detail page with the name of what it shows. */
export function useSetPageTitle(text: string | null): void {
  const context = useContext(PageTitleContext);
  const pathname = usePathname();
  const set = context?.set;
  useEffect(() => {
    if (!set) return;
    set(pathname, text);
    return () => set(pathname, null);
  }, [set, pathname, text]);
}
