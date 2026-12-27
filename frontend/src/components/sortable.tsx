"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useMemo, useState } from "react";

import { cx } from "@/components/ui";

export type SortDirection = "asc" | "desc";
export type SortState<K extends string> = { key: K; direction: SortDirection };
type Comparable = string | number | null | undefined;

/** `items` sorted by the chosen column; empty values last. Clicking a column again flips it. */
export function useSort<T, K extends string>(
  items: T[],
  value: (item: T, key: K) => Comparable,
  initial: SortState<K>,
) {
  const [sort, setSort] = useState(initial);
  const sorted = useMemo(() => {
    const factor = sort.direction === "asc" ? 1 : -1;
    return [...items].sort((a, b) => {
      const x = value(a, sort.key);
      const y = value(b, sort.key);
      if (x == null || x === "") return 1;
      if (y == null || y === "") return -1;
      if (typeof x === "string" && typeof y === "string") return x.localeCompare(y) * factor;
      return (x < y ? -1 : x > y ? 1 : 0) * factor;
    });
  }, [items, value, sort]);
  const toggle = (key: K) =>
    setSort((prev) =>
      prev.key === key
        ? { key, direction: prev.direction === "asc" ? "desc" : "asc" }
        : { key, direction: key === initial.key ? initial.direction : "asc" },
    );
  return { sorted, sort, toggle };
}

/** A table header cell that sorts by its column (announced with aria-sort). */
export function SortHeader<K extends string>({
  label,
  column,
  sort,
  onSort,
  className,
}: {
  label: string;
  column: K;
  sort: SortState<K>;
  onSort: (key: K) => void;
  className?: string;
}) {
  const active = sort.key === column;
  const Icon = !active ? ArrowUpDown : sort.direction === "asc" ? ArrowUp : ArrowDown;
  return (
    <th
      aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}
      className={cx("px-4 py-2 font-medium", className)}
    >
      <button
        type="button"
        onClick={() => onSort(column)}
        className={cx("-mx-1.5 inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-hover hover:text-ink", active && "text-ink")}
      >
        {label}
        <Icon className={cx("size-3", !active && "opacity-40")} aria-hidden />
      </button>
    </th>
  );
}
