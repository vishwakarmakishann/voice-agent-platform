import type { MetadataRoute } from "next";

import { PRODUCT_NAME } from "@/lib/brand";

/** Makes the app installable ("Add to Home Screen"): it then opens full screen, without the
 * browser's address bar. */
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: PRODUCT_NAME,
    short_name: PRODUCT_NAME,
    description: "Voice agent console, call history and analytics",
    start_url: "/console",
    scope: "/",
    display: "standalone",
    background_color: "#f5f5f7",
    theme_color: "#ffffff",
    icons: [
      { src: "/icon/192", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon/512", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icon/maskable", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
