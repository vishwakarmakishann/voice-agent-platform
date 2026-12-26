import type { Metadata } from "next";

import { AccountAdmin } from "@/features/accounts/account-admin";

export const metadata: Metadata = { title: "Accounts" };

export default function AccountsPage() {
  return <AccountAdmin />;
}
