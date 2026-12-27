"use client";

import { type FormEvent, useState } from "react";

import { ActionMenu, type MenuItem } from "@/components/action-menu";
import { useAuth } from "@/components/auth-provider";
import { useConfirm } from "@/components/confirm";
import { Dialog } from "@/components/dialog";
import { useToast } from "@/components/toast";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNotice,
  inputClass,
  ListSkeleton,
  PageHeader,
  SearchInput,
} from "@/components/ui";
import { MIN_PASSWORD_LENGTH } from "@/features/organizations/roles";
import { api, unwrap, type User } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type AccountChange = { is_active?: boolean; is_platform_admin?: boolean; password?: string };

function matches(account: User, query: string): boolean {
  const q = query.trim().toLowerCase();
  return account.email.toLowerCase().includes(q) || (account.display_name ?? "").toLowerCase().includes(q);
}

export function AccountAdmin() {
  const { user } = useAuth();
  if (!user.is_platform_admin) {
    return <ErrorNotice error={new Error("Only platform admins can manage accounts.")} />;
  }
  return <AccountDirectory />;
}

function AccountDirectory() {
  const { user: me } = useAuth();
  const confirm = useConfirm();
  const toast = useToast();
  const accounts = useAsync(async () => unwrap(await api.GET("/api/users")), "accounts");
  const [query, setQuery] = useState("");
  const [resetting, setResetting] = useState<User>();
  const shown = (accounts.data ?? []).filter((account) => matches(account, query));

  async function update(account: User, body: AccountChange, done: string): Promise<boolean> {
    try {
      unwrap(await api.PATCH("/api/users/{user_id}", { params: { path: { user_id: account.id } }, body }));
      accounts.reload();
      toast({ message: done });
      return true;
    } catch (err) {
      toast({ message: err instanceof Error ? err.message : "Update failed", tone: "error" });
      return false;
    }
  }

  function actions(account: User): MenuItem[] {
    const who = account.display_name ?? account.email;
    return [
      { label: "Reset password…", onSelect: () => setResetting(account) },
      account.is_platform_admin
        ? {
            label: "Revoke platform admin",
            onSelect: () => void update(account, { is_platform_admin: false }, `${who} is no longer a platform admin`),
          }
        : {
            label: "Make platform admin",
            onSelect: () => void update(account, { is_platform_admin: true }, `${who} is now a platform admin`),
          },
      account.is_active
        ? {
            label: "Disable account…",
            destructive: true,
            onSelect: async () => {
              const ok = await confirm({
                title: `Disable ${who}?`,
                description: "They are signed out everywhere and cannot sign in until the account is enabled again.",
                confirmLabel: "Disable account",
                destructive: true,
              });
              if (ok) await update(account, { is_active: false }, `${who} disabled`);
            },
          }
        : { label: "Enable account", onSelect: () => void update(account, { is_active: true }, `${who} enabled`) },
    ];
  }

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Accounts"
        description="Every account on this installation. Changes here apply in all organizations."
      />

      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <SearchInput value={query} onChange={setQuery} placeholder="Search accounts" label="Search accounts" />
        <span className="text-sm text-ink-3">
          {accounts.data ? `${shown.length} ${shown.length === 1 ? "account" : "accounts"}` : "\u00a0"}
        </span>
      </div>

      {accounts.error && <ErrorNotice error={accounts.error} onRetry={accounts.reload} />}
      <Card>
        {accounts.loading && !accounts.data ? (
          <ListSkeleton />
        ) : shown.length === 0 ? (
          <EmptyState title="No accounts match your search" />
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-3">
              <tr>
                <th className="px-4 py-2.5 font-medium">Account</th>
                <th className="px-4 py-2.5 font-medium">Last sign-in</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {shown.map((account) => {
                const self = account.id === me.id;
                return (
                  <tr key={account.id}>
                    <td className="px-4 py-3">
                      <p className="font-medium text-ink">
                        {account.display_name ?? account.email}
                        {self && <span className="ml-1.5 text-xs font-normal text-ink-3">(you)</span>}
                      </p>
                      {account.display_name && <p className="text-xs text-ink-3">{account.email}</p>}
                      {account.is_platform_admin && (
                        <div className="mt-1">
                          <Badge tone="accent">Platform admin</Badge>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-ink-3" data-label="Last sign-in">
                      {formatDateTime(account.last_login_at)}
                    </td>
                    <td className="px-4 py-3" data-label="Status">
                      <Badge tone={account.is_active ? "good" : "neutral"}>
                        {account.is_active ? "Active" : "Disabled"}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-right">
                      {!self && <ActionMenu label={`Actions for ${account.email}`} items={actions(account)} />}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>

      {resetting && (
        <ResetPasswordDialog
          key={resetting.id}
          account={resetting}
          onClose={() => setResetting(undefined)}
          onReset={async (password) => {
            const ok = await update(
              resetting,
              { password },
              `Password reset for ${resetting.email}. They were signed out everywhere.`,
            );
            if (ok) setResetting(undefined);
          }}
        />
      )}
    </div>
  );
}

function ResetPasswordDialog({
  account,
  onClose,
  onReset,
}: {
  account: User;
  onClose: () => void;
  onReset: (password: string) => Promise<void>;
}) {
  const [saving, setSaving] = useState(false);
  const formId = `reset-${account.id}`;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    await onReset(String(new FormData(event.currentTarget).get("password")));
    setSaving(false);
  }

  return (
    <Dialog
      open
      title="Reset password"
      description={`${account.email} is signed out everywhere and signs in with the new password.`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} disabled={saving}>
            {saving ? "Saving…" : "Reset password"}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit}>
        <label htmlFor={`${formId}-password`} className="mb-1 block text-sm font-medium text-ink-2">
          New password
        </label>
        <input
          id={`${formId}-password`}
          name="password"
          type="password"
          required
          minLength={MIN_PASSWORD_LENGTH}
          autoComplete="new-password"
          className={inputClass}
        />
        <p className="mt-1 text-xs text-ink-3">At least {MIN_PASSWORD_LENGTH} characters.</p>
      </form>
    </Dialog>
  );
}
