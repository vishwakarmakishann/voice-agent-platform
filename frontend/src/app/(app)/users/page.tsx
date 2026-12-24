import type { Metadata } from "next";

import { UserAdmin } from "@/features/users/user-admin";

export const metadata: Metadata = { title: "Users" };

export default function UsersPage() {
  return <UserAdmin />;
}
