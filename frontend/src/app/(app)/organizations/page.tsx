import type { Metadata } from "next";

import { OrganizationAdmin } from "@/features/organizations/organization-admin";

export const metadata: Metadata = { title: "Organizations" };

export default function OrganizationsPage() {
  return <OrganizationAdmin />;
}
