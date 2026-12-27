"use client";

import { Pencil, UserPlus } from "lucide-react";
import { type FormEvent, useState } from "react";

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
import { api, type Member, type MemberRole, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { MIN_PASSWORD_LENGTH, ROLE_DESCRIPTIONS, RoleOptions } from "./roles";

function message(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function matches(member: Member, query: string): boolean {
  const q = query.trim().toLowerCase();
  return member.email.toLowerCase().includes(q) || (member.display_name ?? "").toLowerCase().includes(q);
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
  const confirm = useConfirm();
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [adding, setAdding] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const members = useAsync(
    async () =>
      unwrap(
        await api.GET("/api/organizations/{organization_id}/members", {
          params: { path: { organization_id: organizationId } },
        }),
      ),
    `members:${organizationId}`,
  );
  const shown = (members.data ?? []).filter((member) => matches(member, query));

  async function run(action: () => Promise<unknown>, done: string, fallback: string) {
    try {
      await action();
      members.reload();
      toast({ message: done });
    } catch (err) {
      toast({ message: message(err, fallback), tone: "error" });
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
      "Role changed",
      "Could not change the role",
    );
  async function remove(member: Member) {
    const ok = await confirm({
      title: `Remove ${member.display_name ?? member.email}?`,
      description: `They lose access to ${organizationName} at once. Their account and other organizations are not affected.`,
      confirmLabel: "Remove member",
      destructive: true,
    });
    if (!ok) return;
    await run(
      async () =>
        unwrap(await api.DELETE("/api/organizations/{organization_id}/members/{user_id}", memberPath(member))),
      "Member removed",
      "Could not remove the member",
    );
  }

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Members"
        description={`People who can sign in to ${organizationName}, and what they can do.`}
        actions={
          <>
            {isOwner && (
              <Button variant="secondary" onClick={() => setRenaming(true)}>
                <Pencil className="size-4" aria-hidden /> Rename organization
              </Button>
            )}
            <Button onClick={() => setAdding(true)}>
              <UserPlus className="size-4" aria-hidden /> Add member
            </Button>
          </>
        }
      />

      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <SearchInput value={query} onChange={setQuery} placeholder="Search members" label="Search members" />
        <span className="text-sm text-ink-3">
          {members.data ? `${shown.length} ${shown.length === 1 ? "member" : "members"}` : "\u00a0"}
        </span>
      </div>

      {members.error && <ErrorNotice error={members.error} onRetry={members.reload} />}
      <Card className="overflow-hidden">
        {members.loading && !members.data ? (
          <ListSkeleton />
        ) : shown.length === 0 ? (
          <EmptyState title="No members match your search" />
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-3">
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
              {shown.map((member) => {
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
                    <td className="px-4 py-3 text-ink-3" data-label="Last sign-in">
                      {formatDateTime(member.last_login_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {!self && !locked && (
                        <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => void remove(member)}>
                          Remove
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>

      <AddMemberDialog
        open={adding}
        onClose={() => setAdding(false)}
        organizationId={organizationId}
        canGrantOwner={isOwner}
        onAdded={() => {
          setAdding(false);
          members.reload();
          toast({ message: "Member added" });
        }}
      />
      {isOwner && <RenameOrganizationDialog open={renaming} onClose={() => setRenaming(false)} />}
    </div>
  );
}

function RenameOrganizationDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { membership, refresh } = useAuth();
  const toast = useToast();
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  if (!membership) return null;
  const organization = membership.organization;
  const formId = "rename-organization";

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
      onClose();
      toast({ message: "Organization renamed" });
    } catch (err) {
      setError(message(err, "Could not rename the organization"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      title="Rename organization"
      description={`Its short name stays ${organization.slug}.`}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} disabled={saving}>
            {saving ? "Saving…" : "Save name"}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit} className="space-y-3">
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
        </div>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
      </form>
    </Dialog>
  );
}

/** Adds an existing account to an organization, or creates the account (with a first password). */
export function AddMemberDialog({
  open,
  onClose,
  organizationId,
  canGrantOwner,
  defaultRole = "viewer",
  title = "Add a member",
  onAdded,
}: {
  open: boolean;
  onClose: () => void;
  organizationId: string;
  canGrantOwner: boolean;
  defaultRole?: MemberRole;
  title?: string;
  onAdded: () => void;
}) {
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [role, setRole] = useState<MemberRole>(defaultRole);
  const formId = `add-member-${organizationId}`;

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
      setError(message(err, "Could not add the member"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} disabled={saving}>
            {saving ? "Adding…" : "Add member"}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit} className="space-y-3">
        <div>
          <label htmlFor={`${formId}-email`} className="mb-1 block text-sm font-medium text-ink-2">
            Email
          </label>
          <input id={`${formId}-email`} name="email" type="email" required className={inputClass} />
        </div>
        <div>
          <label htmlFor={`${formId}-role`} className="mb-1 block text-sm font-medium text-ink-2">
            Role
          </label>
          <select
            id={`${formId}-role`}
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
            <label htmlFor={`${formId}-name`} className="mb-1 block text-sm font-medium text-ink-2">
              Name (optional)
            </label>
            <input id={`${formId}-name`} name="display_name" maxLength={200} className={inputClass} />
          </div>
          <div>
            <label htmlFor={`${formId}-password`} className="mb-1 block text-sm font-medium text-ink-2">
              Initial password
            </label>
            <input
              id={`${formId}-password`}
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
      </form>
    </Dialog>
  );
}
