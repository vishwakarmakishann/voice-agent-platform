import type { Metadata } from "next";

import { MoreMenu } from "@/components/app-shell";

export const metadata: Metadata = { title: "More" };

export default function MorePage() {
  return <MoreMenu />;
}
