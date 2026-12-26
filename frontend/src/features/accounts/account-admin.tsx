"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, ErrorNotice, inputClass, PageHeader, Spinner } from "@/components/ui";
import { MIN_PASSWORD_LENGTH } from "@/features/organizations/roles";
import { api, unwrap, type User } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type AccountChange = { is_active?: boolean; is_platform_admin?: boolean; password?: string };

export function AccountAdmin() {
  const { user } = useAuth();
  if (!user.is_platform_admin) {
    return <ErrorNotice error={new Error("Only platform admins can manage accounts.")} />;
  }
  return <AccountDirectory />;
}

function AccountDirectory() {
  const { user: me } = useAuth();
  const accounts = useAsync(async () => unwrap(await api.GET("/api/users")), "accounts");
  const [error, setError] = useState<Error>();
  const [notice, setNotice] = useState<string>();
  const [resetting, setResetting] = useState<string>();

  async function update(account: User, body: AccountChange, done?: string) {
    setError(undefined);
    setNotice(undefined);
    try {
      unwrap(await api.PATCH("/api/users/{user_id}", { params: { path: { user_id: account.id } }, body }));
      accounts.reload();
      if (done) setNotice(done);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Update failed"));
      return false;
    }
  }

  async function onResetPassword(event: FormEvent<HTMLFormElement>, account: User) {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password"));
    if (await update(account, { password }, `Password reset for ${account.email}. They were signed out everywhere.`)) {
      setResetting(undefined);
    }
  }

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow="Platform"
        title="Accounts"
        description="Every account on this installation. Changes here apply in all organizations."
      />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}
      {notice && (
        <p role="status" className="mb-4 rounded-control border border-good-line bg-good-subtle px-3 py-2 text-sm text-good">
          {notice}
        </p>
      )}
      <Card className="overflow-x-auto">
        {accounts.error && <ErrorNotice error={accounts.error} onRetry={accounts.reload} />}
        {accounts.loading && !accounts.data ? (
          <div className="px-5">
            <Spinner />
          </div>
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line bg-subtle text-left text-xs text-ink-3">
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
              {accounts.data?.map((account) => {
                const self = account.id === me.id;
                return (
                  <tr key={account.id} className="align-top">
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
                    <td className="px-4 py-3 text-ink-2" data-label="Last sign-in">
                      {formatDateTime(account.last_login_at)}
                    </td>
                    <td className="px-4 py-3" data-label="Status">
                      <Badge tone={account.is_active ? "good" : "neutral"}>
                        {account.is_active ? "Active" : "Disabled"}
                      </Badge>
                    </td>
                    <td className="px-4 py-3">
                      {resetting === account.id ? (
                        <form onSubmit={(e) => void onResetPassword(e, account)} className="flex flex-wrap gap-2">
                          <label htmlFor={`reset-${account.id}`} className="sr-only">
                            New password for {account.email}
                          </label>
                          <input
                            id={`reset-${account.id}`}
                            name="password"
                            type="password"
                            required
                            minLength={MIN_PASSWORD_LENGTH}
                            autoComplete="new-password"
                            placeholder={`New password (${MIN_PASSWORD_LENGTH}+ characters)`}
                            className={`${inputClass} w-56 py-1`}
                          />
                          <Button type="submit" className="px-2 py-1 text-xs">
                            Save
                          </Button>
                          <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setResetting(undefined)}>
                            Cancel
                          </Button>
                        </form>
                      ) : (
                        <div className="flex flex-wrap justify-end gap-1">
                          {!self && (
                            <>
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs"
                                onClick={() => setResetting(account.id)}
                              >
                                Reset password
                              </Button>
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs"
                                onClick={() => void update(account, { is_platform_admin: !account.is_platform_admin })}
                              >
                                {account.is_platform_admin ? "Revoke platform admin" : "Make platform admin"}
                              </Button>
                              <Button
                                variant="ghost"
                                className="px-2 py-1 text-xs"
                                onClick={() => void update(account, { is_active: !account.is_active })}
                              >
                                {account.is_active ? "Disable" : "Enable"}
                              </Button>
                            </>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
