import type { Metadata } from "next";

import { CallDetailView } from "@/features/calls/call-detail";

export const metadata: Metadata = { title: "Call" };

export default async function CallPage(props: PageProps<"/calls/[id]">) {
  const { id } = await props.params;
  return <CallDetailView callId={id} />;
}
