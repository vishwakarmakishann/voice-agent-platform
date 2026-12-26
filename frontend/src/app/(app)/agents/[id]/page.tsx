import type { Metadata } from "next";

import { AgentEditor } from "@/features/agents/agent-editor";

export const metadata: Metadata = { title: "Agent" };

export default async function AgentPage(props: PageProps<"/agents/[id]">) {
  const { id } = await props.params;
  return <AgentEditor agentId={id} />;
}
