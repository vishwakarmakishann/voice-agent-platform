import type { Metadata } from "next";

import { ToolEditor } from "@/features/tools/tool-editor";

export const metadata: Metadata = { title: "Tool" };

export default async function ToolPage(props: PageProps<"/tools/[id]">) {
  const { id } = await props.params;
  return <ToolEditor toolId={id} />;
}
