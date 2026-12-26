import { LogoGlyph } from "@/components/logo";

/** The app icon (the sound-wave mark on the dark tile), drawn for generated images. `inset` is the
 * share of the tile left as margin around the mark (maskable icons need a safe zone). */
export function BrandMark({ size, inset, rounded }: { size: number; inset: number; rounded: boolean }) {
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "#1a1a18",
        borderRadius: rounded ? size * 0.22 : 0,
      }}
    >
      <LogoGlyph size={Math.round(size * (1 - 2 * inset) * 0.62)} color="#ffffff" />
    </div>
  );
}
