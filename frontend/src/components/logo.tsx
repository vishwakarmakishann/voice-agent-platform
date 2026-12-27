import { PRODUCT_NAME } from "@/lib/brand";

/** The mark: five rounded bars of an abstract sound wave (x, height), in a 24-unit box. */
const BARS: [number, number][] = [
  [3.2, 7],
  [7.6, 14],
  [12, 20],
  [16.4, 11],
  [20.8, 5],
];
const BAR_WIDTH = 2.6;

/** The sound-wave glyph in `color`. Plain SVG, so the app and the generated icons share it. */
export function LogoGlyph({ size, color }: { size: number; color: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden>
      {BARS.map(([x, height]) => (
        <rect
          key={x}
          x={x - BAR_WIDTH / 2}
          y={12 - height / 2}
          width={BAR_WIDTH}
          height={height}
          rx={BAR_WIDTH / 2}
          fill={color}
        />
      ))}
    </svg>
  );
}

/** The mark on its tile, followed by the product name unless `markOnly`. */
export function Logo({ markOnly = false, size = 28 }: { markOnly?: boolean; size?: number }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span
        className="flex shrink-0 items-center justify-center rounded-[7px] bg-ink text-on-ink"
        style={{ width: size, height: size }}
      >
        <LogoGlyph size={Math.round(size * 0.62)} color="currentColor" />
      </span>
      {markOnly ? (
        <span className="sr-only">{PRODUCT_NAME}</span>
      ) : (
        <span className="text-[16px] font-semibold tracking-[-0.01em] text-ink">{PRODUCT_NAME}</span>
      )}
    </span>
  );
}
