/** The app icon (the sparkle mark on the dark tile), drawn for generated images. `inset` is the
 * share of the tile left as margin around the mark (maskable icons need a safe zone). */
export function BrandMark({ size, inset, rounded }: { size: number; inset: number; rounded: boolean }) {
  const mark = Math.round(size * (1 - 2 * inset) * 0.55);
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "#1d1d1f",
        borderRadius: rounded ? size * 0.22 : 0,
      }}
    >
      {/* The Lucide "sparkles" icon, as used in the app's header. */}
      <svg
        width={mark}
        height={mark}
        viewBox="0 0 24 24"
        fill="none"
        stroke="#ffffff"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z" />
        <path d="M20 2v4" />
        <path d="M22 4h-4" />
        <circle cx="4" cy="20" r="2" />
      </svg>
    </div>
  );
}
