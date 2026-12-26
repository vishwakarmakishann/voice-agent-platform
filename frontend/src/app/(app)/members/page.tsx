import type { Metadata } from "next";

import { Members } from "@/features/organizations/members";

export const metadata: Metadata = { title: "Members" };

export default function MembersPage() {
  return <Members />;
}
