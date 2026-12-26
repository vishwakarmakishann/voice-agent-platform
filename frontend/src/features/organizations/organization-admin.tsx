"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, CardHeader, EmptyState, ErrorNotice, inputClass, PageHeader, Spinner } from "@/components/ui";
import { api, unwrap } from "@/lib/api/client";
import { formatDateTime, formatNumber } from "@/lib/format";
import { slugify } from "@/lib/slug";
import { useAsync } from "@/lib/use-async";

import { AddMember } from "./members";
import { MIN_PASSWORD_LENGTH } from "./roles";

export function OrganizationAdmin() {
  const { user } = useAuth();
  if (!user.is_platform_admin) {
    return <ErrorNotice error={new Error("Only platform admins can manage organizations.")} />;
  }
  return <OrganizationDirectory />;
}

function OrganizationDirectory() {
  const { refresh } = useAuth();
  const organizations = useAsync(async () => unwrap(await api.GET("/api/organizations")), "organizations");
  const [addingOwnerTo, setAddingOwnerTo] = useState<string>();

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow="Platform"
        title="Organizations"
        description="Each organization sees only its own calls. Create one per company you serve."
      />
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Card className="overflow-x-auto">
          {organizations.error && <ErrorNotice error={organizations.error} onRetry={organizations.reload} />}
          {organizations.loading && !organizations.data ? (
            <div className="px-5">
              <Spinner />
            </div>
          ) : organizations.data?.length === 0 ? (
            <EmptyState title="No organizations yet">Create the first one with the form.</EmptyState>
          ) : (
            <table className="data-table w-full text-sm">
              <thead className="border-b border-line bg-subtle text-left text-xs text-ink-3">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Organization</th>
                  <th className="px-4 py-2.5 font-medium">Members</th>
                  <th className="px-4 py-2.5 font-medium">Created</th>
                  <th className="px-4 py-2.5 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {organizations.data?.map((organization) => (
                  <tr key={organization.id}>
                    <td className="px-4 py-3">
                      <p className="font-medium text-ink">{organization.name}</p>
                      <p className="text-xs text-ink-3">{organization.slug}</p>
                    </td>
                    <td className="px-4 py-3 text-ink-2 tabular-nums" data-label="Members">
                      {formatNumber(organization.member_count)}
                    </td>
                    <td className="px-4 py-3 text-ink-2" data-label="Created">
                      {formatDateTime(organization.created_at)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button
                        variant="ghost"
                        className="px-2 py-1 text-xs"
                        onClick={() => setAddingOwnerTo(organization.id)}
                      >
                        {organization.member_count === 0 ? "Add owner" : "Add member"}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <div className="space-y-4">
          {addingOwnerTo ? (
            <>
              <AddMember
                key={addingOwnerTo}
                organizationId={addingOwnerTo}
                canGrantOwner
                defaultRole="owner"
                title={`Add to ${organizations.data?.find((o) => o.id === addingOwnerTo)?.name ?? "organization"}`}
                onAdded={() => {
                  setAddingOwnerTo(undefined);
                  organizations.reload();
                  void refresh(); // you may have added yourself: show it in the switcher
                }}
              />
              <Button variant="ghost" className="w-full" onClick={() => setAddingOwnerTo(undefined)}>
                Cancel
              </Button>
            </>
          ) : (
            <CreateOrganization onCreated={organizations.reload} />
          )}
        </div>
      </div>
    </div>
  );
}

function CreateOrganization({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const form = new FormData(formEl);
    setSaving(true);
    setError(undefined);
    let created = false;
    try {
      const organization = unwrap(await api.POST("/api/organizations", { body: { name: name.trim(), slug } }));
      created = true;
      unwrap(
        await api.POST("/api/organizations/{organization_id}/members", {
          params: { path: { organization_id: organization.id } },
          body: {
            email: String(form.get("owner_email")),
            role: "owner",
            display_name: String(form.get("owner_name") || "") || null,
            password: String(form.get("owner_password") || "") || null,
          },
        }),
      );
      formEl.reset();
      setName("");
      setSlug("");
      setSlugEdited(false);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Request failed";
      setError(
        created
          ? `The organization was created, but its owner could not be added: ${message}. Use "Add owner" in the list.`
          : message,
      );
    } finally {
      setSaving(false);
      if (created) onCreated();
    }
  }

  return (
    <Card>
      <CardHeader title="Create an organization" />
      <form onSubmit={onSubmit} className="space-y-3 px-5 py-4">
        <div>
          <label htmlFor="org-name" className="mb-1 block text-sm font-medium text-ink-2">
            Name
          </label>
          <input
            id="org-name"
            required
            maxLength={200}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (!slugEdited) setSlug(slugify(e.target.value));
            }}
            className={inputClass}
          />
        </div>
        <div>
          <label htmlFor="org-slug" className="mb-1 block text-sm font-medium text-ink-2">
            Short name
          </label>
          <input
            id="org-slug"
            required
            maxLength={63}
            pattern="[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
            value={slug}
            onChange={(e) => {
              setSlug(e.target.value);
              setSlugEdited(true);
            }}
            className={inputClass}
          />
          <p className="mt-1 text-xs text-ink-3">Lowercase letters, digits and hyphens. Cannot be changed later.</p>
        </div>
        <fieldset className="space-y-3 rounded-control border border-line p-3">
          <legend className="px-1 text-xs text-ink-3">First owner</legend>
          <div>
            <label htmlFor="owner-email" className="mb-1 block text-sm font-medium text-ink-2">
              Email
            </label>
            <input id="owner-email" name="owner_email" type="email" required className={inputClass} />
          </div>
          <div>
            <label htmlFor="owner-name" className="mb-1 block text-sm font-medium text-ink-2">
              Name (new accounts, optional)
            </label>
            <input id="owner-name" name="owner_name" maxLength={200} className={inputClass} />
          </div>
          <div>
            <label htmlFor="owner-password" className="mb-1 block text-sm font-medium text-ink-2">
              Initial password (new accounts)
            </label>
            <input
              id="owner-password"
              name="owner_password"
              type="password"
              minLength={MIN_PASSWORD_LENGTH}
              autoComplete="new-password"
              className={inputClass}
            />
          </div>
        </fieldset>
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        )}
        <Button type="submit" disabled={saving} className="w-full">
          {saving ? "Creating…" : "Create organization"}
        </Button>
      </form>
    </Card>
  );
}
