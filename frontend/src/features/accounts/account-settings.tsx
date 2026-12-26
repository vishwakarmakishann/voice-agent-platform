"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, CardHeader, inputClass, PageHeader } from "@/components/ui";
import { MIN_PASSWORD_LENGTH } from "@/features/organizations/roles";
import { api, unwrap } from "@/lib/api/client";
import { humanize } from "@/lib/format";

export function AccountSettings() {
  const { user } = useAuth();
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader eyebrow="Account" title={user.display_name ?? user.email} description={user.email} />
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader title="Organizations" />
          {user.organizations.length === 0 ? (
            <p className="px-5 py-4 text-sm text-ink-3">You are not a member of any organization.</p>
          ) : (
            <ul className="divide-y divide-line">
              {user.organizations.map((m) => (
                <li key={m.organization.id} className="flex items-center justify-between px-5 py-3 text-sm">
                  <span className="font-medium text-ink">{m.organization.name}</span>
                  <span className="text-ink-3">{humanize(m.role)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <ChangePassword />
      </div>
    </div>
  );
}

function ChangePassword() {
  const [error, setError] = useState<string>();
  const [done, setDone] = useState(false);
  const [saving, setSaving] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    const next = String(form.get("new_password"));
    setDone(false);
    if (next !== String(form.get("confirm_password"))) {
      setError("The new passwords do not match.");
      return;
    }
    setSaving(true);
    setError(undefined);
    try {
      unwrap(
        await api.POST("/api/auth/password", {
          body: { current_password: String(form.get("current_password")), new_password: next },
        }),
      );
      formEl.reset();
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the password");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Change password" />
      <form onSubmit={onSubmit} className="space-y-3 px-5 py-4">
        <div>
          <label htmlFor="current-password" className="mb-1 block text-sm font-medium text-ink-2">
            Current password
          </label>
          <input
            id="current-password"
            name="current_password"
            type="password"
            required
            autoComplete="current-password"
            className={inputClass}
          />
        </div>
        <div>
          <label htmlFor="new-password" className="mb-1 block text-sm font-medium text-ink-2">
            New password
          </label>
          <input
            id="new-password"
            name="new_password"
            type="password"
            required
            minLength={MIN_PASSWORD_LENGTH}
            autoComplete="new-password"
            className={inputClass}
          />
          <p className="mt-1 text-xs text-ink-3">At least {MIN_PASSWORD_LENGTH} characters.</p>
        </div>
        <div>
          <label htmlFor="confirm-password" className="mb-1 block text-sm font-medium text-ink-2">
            Repeat new password
          </label>
          <input
            id="confirm-password"
            name="confirm_password"
            type="password"
            required
            minLength={MIN_PASSWORD_LENGTH}
            autoComplete="new-password"
            className={inputClass}
          />
        </div>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        {done && (
          <p role="status" className="text-sm text-good">
            Password changed. Your other sessions were signed out.
          </p>
        )}
        <Button type="submit" disabled={saving} className="w-full">
          {saving ? "Saving…" : "Change password"}
        </Button>
      </form>
    </Card>
  );
}
