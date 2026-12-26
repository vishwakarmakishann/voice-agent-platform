import type { Metadata } from "next";

import { NewTool } from "@/features/tools/new-tool";

export const metadata: Metadata = { title: "New tool" };

export default function NewToolPage() {
  return <NewTool />;
}
