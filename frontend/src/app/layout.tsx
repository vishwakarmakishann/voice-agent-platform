import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";

import { PRODUCT_NAME } from "@/lib/brand";
import { parseTheme, THEME_COOKIE } from "@/lib/theme";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: PRODUCT_NAME, template: `%s · ${PRODUCT_NAME}` },
  description: "Voice agent console, call history and analytics",
  // Added to the home screen, it opens full screen like an app (see manifest.ts).
  appleWebApp: { capable: true, title: PRODUCT_NAME, statusBarStyle: "default" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Draw under the notch and home indicator; the shell pads with the safe-area insets.
  viewportFit: "cover",
  // The browser bar follows the system theme (the top bar's colour in each).
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#1a1a19" },
  ],
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // A chosen theme is set before the first paint; "system" leaves it to the browser.
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);
  return (
    <html lang="en" className="h-full" data-theme={theme === "system" ? undefined : theme}>
      <body className="min-h-full font-sans">{children}</body>
    </html>
  );
}
