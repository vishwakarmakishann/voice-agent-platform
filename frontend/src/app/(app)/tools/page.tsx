import type { Metadata } from "next";

import { ToolList } from "@/features/tools/tool-list";

export const metadata: Metadata = { title: "Tools" };

export default function ToolsPage() {
  return <ToolList />;
}
