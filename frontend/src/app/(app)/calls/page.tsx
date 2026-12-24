import type { Metadata } from "next";

import { CallList } from "@/features/calls/call-list";

export const metadata: Metadata = { title: "Calls" };

export default function CallsPage() {
  return <CallList />;
}
