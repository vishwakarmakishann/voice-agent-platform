"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, CardHeader, ErrorNotice, inputClass, PageHeader, Spinner } from "@/components/ui";
import { api, type Member, type MemberRole, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { MIN_PASSWORD_LENGTH, ROLE_DESCRIPTIONS, RoleOptions } from "./roles";

function asError(err: unknown, fallback: string): Error {
  return err instanceof Error ? err : new Error(fallback);
}

export function Members() {
  const { membership, canManage } = useAuth();
  if (!membership || !canManage) {
    return <ErrorNotice error={new Error("Only owners and admins of an organization can manage its members.")} />;
  }
  return <MemberDirectory organizationId={membership.organization.id} organizationName={membership.organization.name} />;
}

function MemberDirectory({ organizationId, organizationName }: { organizationId: string; organizationName: string }) {
  const { user: me, isOwner } = useAuth();
  const [error, setError] = useState<Error>();
  const [confirming, setConfirming] = useState<string>();
  const members = useAsync(
    async () =>
      unwrap(
        await api.GET("/api/organizations/{organization_id}/members", {
          params: { path: { organization_id: organizationId } },
        }),
      ),
    `members:${organizationId}`,
  );

  async function run(action: () => Promise<unknown>, fallback: string) {
    setError(undefined);
    try {
      await action();
      members.reload();
    } catch (err) {
      setError(asError(err, fallback));
    }
  }

  const memberPath = (member: Member) => ({
    params: { path: { organization_id: organizationId, user_id: member.user_id } },
  });
  const changeRole = (member: Member, role: MemberRole) =>
    run(
      async () =>
        unwrap(
          await api.PATCH("/api/organizations/{organization_id}/members/{user_id}", {
            ...memberPath(member),
            body: { role },
          }),
        ),
      "Could not change the role",
    );
  const remove = (member: Member) =>
    run(async () => {
      setConfirming(undefined);
      unwrap(await api.DELETE("/api/organizations/{organization_id}/members/{user_id}", memberPath(member)));
    }, "Could not remove the member");

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow={organizationName}
        title="Members"
        description="People who can sign in to this organization, and what they can do."
      />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Card className="overflow-x-auto">
          {members.error && <ErrorNotice error={members.error} onRetry={members.reload} />}
          {members.loading && !members.data ? (
            <div className="px-5">
              <Spinner />
            </div>
          ) : (
            <table className="data-table w-full text-sm">
              <thead className="border-b border-line bg-subtle text-left text-xs text-ink-3">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Member</th>
                  <th className="px-4 py-2.5 font-medium">Role</th>
                  <th className="px-4 py-2.5 font-medium">Last sign-in</th>
                  <th className="px-4 py-2.5 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {members.data?.map((member) => {
                  const self = member.user_id === me.id;
                  // Only owners change an owner's role or grant the owner role.
                  const locked = member.role === "owner" && !isOwner;
                  return (
                    <tr key={member.user_id}>
                      <td className="px-4 py-3">
                        <p className="font-medium text-ink">
                          {member.display_name ?? member.email}
                          {self && <span className="ml-1.5 text-xs font-normal text-ink-3">(you)</span>}
                        </p>
                        {member.display_name && <p className="text-xs text-ink-3">{member.email}</p>}
                        {!member.is_active && (
                          <div className="mt-1">
                            <Badge>Account disabled</Badge>
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3" data-label="Role">
                        <label htmlFor={`role-${member.user_id}`} className="sr-only">
                          Role for {member.email}
                        </label>
                        <select
                          id={`role-${member.user_id}`}
                          value={member.role}
                          disabled={locked}
                          onChange={(e) => void changeRole(member, e.target.value as MemberRole)}
                          className={`${inputClass} w-auto py-1`}
                        >
                          <RoleOptions canGrantOwner={isOwner || member.role === "owner"} />
                        </select>
                      </td>
                      <td className="px-4 py-3 text-ink-2" data-label="Last sign-in">
                        {formatDateTime(member.last_login_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {!self &&
                          !locked &&
                          (confirming === member.user_id ? (
                            <span className="inline-flex gap-1">
                              <Button variant="danger" className="px-2 py-1 text-xs" onClick={() => void remove(member)}>
                                Remove
                              </Button>
                              <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setConfirming(undefined)}>
                                Cancel
                              </Button>
                            </span>
                          ) : (
                            <Button
                              variant="ghost"
                              className="px-2 py-1 text-xs"
                              onClick={() => setConfirming(member.user_id)}
                            >
                              Remove…
                            </Button>
                          ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
        <div className="space-y-4">
          {isOwner && <RenameOrganization />}
          <AddMember organizationId={organizationId} canGrantOwner={isOwner} onAdded={members.reload} />
        </div>
      </div>
    </div>
  );
}

function RenameOrganization() {
  const { membership, refresh } = useAuth();
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  if (!membership) return null;
  const organization = membership.organization;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("name")).trim();
    setSaving(true);
    setError(undefined);
    try {
      unwrap(
        await api.PATCH("/api/organizations/{organization_id}", {
          params: { path: { organization_id: organization.id } },
          body: { name },
        }),
      );
      await refresh();
    } catch (err) {
      setError(asError(err, "Could not rename the organization").message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Organization" />
      <form onSubmit={onSubmit} className="space-y-3 px-5 py-4">
        <div>
          <label htmlFor="organization-name" className="mb-1 block text-sm font-medium text-ink-2">
            Name
          </label>
          <input
            id="organization-name"
            name="name"
            required
            maxLength={200}
            defaultValue={organization.name}
            className={inputClass}
          />
          <p className="mt-1 text-xs text-ink-3">Short name: {organization.slug}</p>
        </div>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        <Button type="submit" variant="secondary" disabled={saving} className="w-full">
          {saving ? "Saving…" : "Save name"}
        </Button>
      </form>
    </Card>
  );
}

export function AddMember({
  organizationId,
  canGrantOwner,
  defaultRole = "viewer",
  title = "Add a member",
  onAdded,
}: {
  organizationId: string;
  canGrantOwner: boolean;
  defaultRole?: MemberRole;
  title?: string;
  onAdded: () => void;
}) {
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [role, setRole] = useState<MemberRole>(defaultRole);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setSaving(true);
    setError(undefined);
    try {
      unwrap(
        await api.POST("/api/organizations/{organization_id}/members", {
          params: { path: { organization_id: organizationId } },
          body: {
            email: String(form.get("email")),
            role,
            display_name: String(form.get("display_name") || "") || null,
            password: String(form.get("password") || "") || null,
          },
        }),
      );
      formEl.reset();
      setRole(defaultRole);
      onAdded();
    } catch (err) {
      setError(asError(err, "Could not add the member").message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader title={title} />
      <form onSubmit={onSubmit} className="space-y-3 px-5 py-4">
        <div>
          <label htmlFor={`${organizationId}-email`} className="mb-1 block text-sm font-medium text-ink-2">
            Email
          </label>
          <input id={`${organizationId}-email`} name="email" type="email" required className={inputClass} />
        </div>
        <div>
          <label htmlFor={`${organizationId}-role`} className="mb-1 block text-sm font-medium text-ink-2">
            Role
          </label>
          <select
            id={`${organizationId}-role`}
            value={role}
            onChange={(e) => setRole(e.target.value as MemberRole)}
            className={inputClass}
          >
            <RoleOptions canGrantOwner={canGrantOwner} />
          </select>
          <p className="mt-1 text-xs text-ink-3">{ROLE_DESCRIPTIONS[role]}</p>
        </div>
        <fieldset className="space-y-3 rounded-control border border-line p-3">
          <legend className="px-1 text-xs text-ink-3">Only for someone without an account yet</legend>
          <div>
            <label htmlFor={`${organizationId}-name`} className="mb-1 block text-sm font-medium text-ink-2">
              Name (optional)
            </label>
            <input id={`${organizationId}-name`} name="display_name" maxLength={200} className={inputClass} />
          </div>
          <div>
            <label htmlFor={`${organizationId}-password`} className="mb-1 block text-sm font-medium text-ink-2">
              Initial password
            </label>
            <input
              id={`${organizationId}-password`}
              name="password"
              type="password"
              minLength={MIN_PASSWORD_LENGTH}
              autoComplete="new-password"
              className={inputClass}
            />
            <p className="mt-1 text-xs text-ink-3">At least {MIN_PASSWORD_LENGTH} characters. They can change it later.</p>
          </div>
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        <Button type="submit" disabled={saving} className="w-full">
          {saving ? "Adding…" : "Add member"}
        </Button>
      </form>
    </Card>
  );
}
