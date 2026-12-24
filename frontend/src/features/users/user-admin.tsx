"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, CardHeader, ErrorNotice, inputClass, PageHeader, Spinner } from "@/components/ui";
import { api, unwrap, type User } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

const MIN_PASSWORD_LENGTH = 12;

export function UserAdmin() {
  const { user: me, isAdmin } = useAuth();
  const users = useAsync(async () => unwrap(await api.GET("/api/users")), "users");
  const [error, setError] = useState<Error>();

  if (!isAdmin) {
    return <ErrorNotice error={new Error("Only admins can manage users.")} />;
  }

  async function update(user: User, body: { role?: "admin" | "viewer"; is_active?: boolean }) {
    setError(undefined);
    try {
      unwrap(await api.PATCH("/api/users/{user_id}", { params: { path: { user_id: user.id } }, body }));
      users.reload();
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Update failed"));
    }
  }

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="Users" description="People who can sign in to this dashboard." />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} />
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Card className="overflow-x-auto">
          {users.error && <ErrorNotice error={users.error} onRetry={users.reload} />}
          {users.loading && !users.data ? (
            <div className="px-5">
              <Spinner />
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-medium">User</th>
                  <th className="px-4 py-2.5 font-medium">Role</th>
                  <th className="px-4 py-2.5 font-medium">Last sign-in</th>
                  <th className="px-4 py-2.5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {users.data?.map((user) => {
                  const self = user.id === me.id;
                  return (
                    <tr key={user.id}>
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-900">{user.display_name ?? user.email}</p>
                        <p className="text-xs text-slate-500">{user.email}</p>
                      </td>
                      <td className="px-4 py-3">
                        <label htmlFor={`role-${user.id}`} className="sr-only">
                          Role for {user.email}
                        </label>
                        <select
                          id={`role-${user.id}`}
                          value={user.role}
                          disabled={self}
                          onChange={(e) => void update(user, { role: e.target.value as User["role"] })}
                          className={`${inputClass} w-auto py-1`}
                        >
                          <option value="viewer">Viewer</option>
                          <option value="admin">Admin</option>
                        </select>
                      </td>
                      <td className="px-4 py-3 text-slate-600">{formatDateTime(user.last_login_at)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <Badge tone={user.is_active ? "green" : "neutral"}>
                            {user.is_active ? "active" : "disabled"}
                          </Badge>
                          {!self && (
                            <Button
                              variant="ghost"
                              className="px-2 py-1 text-xs"
                              onClick={() => void update(user, { is_active: !user.is_active })}
                            >
                              {user.is_active ? "Disable" : "Enable"}
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
        <CreateUser onCreated={users.reload} />
      </div>
    </div>
  );
}

function CreateUser({ onCreated }: { onCreated: () => void }) {
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setSaving(true);
    setError(undefined);
    try {
      unwrap(
        await api.POST("/api/users", {
          body: {
            email: String(form.get("email")),
            display_name: String(form.get("display_name") || "") || null,
            password: String(form.get("password")),
            role: form.get("role") === "admin" ? "admin" : "viewer",
          },
        }),
      );
      formEl.reset();
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the user");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Add a user" />
      <form onSubmit={onSubmit} className="space-y-3 px-5 py-4">
        <div>
          <label htmlFor="new-email" className="mb-1 block text-sm font-medium text-slate-700">Email</label>
          <input id="new-email" name="email" type="email" required className={inputClass} />
        </div>
        <div>
          <label htmlFor="new-name" className="mb-1 block text-sm font-medium text-slate-700">Name (optional)</label>
          <input id="new-name" name="display_name" className={inputClass} />
        </div>
        <div>
          <label htmlFor="new-password" className="mb-1 block text-sm font-medium text-slate-700">
            Initial password
          </label>
          <input
            id="new-password"
            name="password"
            type="password"
            required
            minLength={MIN_PASSWORD_LENGTH}
            autoComplete="new-password"
            className={inputClass}
          />
          <p className="mt-1 text-xs text-slate-500">At least {MIN_PASSWORD_LENGTH} characters.</p>
        </div>
        <div>
          <label htmlFor="new-role" className="mb-1 block text-sm font-medium text-slate-700">Role</label>
          <select id="new-role" name="role" defaultValue="viewer" className={inputClass}>
            <option value="viewer">Viewer: can view calls and analytics</option>
            <option value="admin">Admin: can also delete calls and manage users</option>
          </select>
        </div>
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        <Button type="submit" disabled={saving} className="w-full">
          {saving ? "Adding…" : "Add user"}
        </Button>
      </form>
    </Card>
  );
}
