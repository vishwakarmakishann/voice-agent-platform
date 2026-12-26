import type { MemberRole } from "@/lib/api/client";

/** Same minimum as the API (MIN_PASSWORD_LENGTH in auth/passwords.py). */
export const MIN_PASSWORD_LENGTH = 8;

export const ROLE_DESCRIPTIONS: Record<MemberRole, string> = {
  viewer: "Can view calls, recordings and analytics.",
  admin: "Can also delete and re-analyze calls, and manage members.",
  owner: "Can also manage owners and rename the organization.",
};

export function RoleOptions({ canGrantOwner }: { canGrantOwner: boolean }) {
  return (
    <>
      <option value="viewer">Viewer</option>
      <option value="admin">Admin</option>
      <option value="owner" disabled={!canGrantOwner}>
        Owner
      </option>
    </>
  );
}
