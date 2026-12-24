import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Voice Platform", template: "%s · Voice Platform" },
  description: "Voice agent console, call history and analytics",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full">
      <body className="min-h-full font-sans">{children}</body>
    </html>
  );
}
