import { ImageResponse } from "next/og";

import { BrandMark } from "./brand-mark";

/** Home-screen and install icons (see manifest.ts): /icon/192, /icon/512, /icon/maskable. */
export function generateImageMetadata() {
  return [
    { id: "192", size: { width: 192, height: 192 }, contentType: "image/png" },
    { id: "512", size: { width: 512, height: 512 }, contentType: "image/png" },
    { id: "maskable", size: { width: 512, height: 512 }, contentType: "image/png" },
  ];
}

export default async function Icon({ id }: { id: Promise<string> }) {
  const which = await id;
  const size = which === "192" ? 192 : 512;
  // Maskable icons are cropped by the launcher: a full-bleed tile with the mark in the safe zone.
  const maskable = which === "maskable";
  return new ImageResponse(<BrandMark size={size} inset={maskable ? 0.1 : 0} rounded={!maskable} />, {
    width: size,
    height: size,
  });
}
