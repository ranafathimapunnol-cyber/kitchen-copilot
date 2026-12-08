"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Building2, Link2, Pencil, Power, PowerOff, UserPlus } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { PLATFORM_API, type OrgAdmin, type OrgInvite, type OrganizationDetail } from "@/lib/platform";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { BrandingSection } from "@/components/platform/CampusMediaSection";
import InviteLinkDialog from "@/components/platform/InviteLinkDialog";
import OrganizationDialogs, { type OrgDialog } from "@/components/platform/OrganizationDialogs";
import BrandCard from "@/components/platform/BrandCard";
import { OrganizationHero } from "@/components/platform/OrganizationSummary";
import { Section, usePlatformGet } from "@/components/platform/parts";

/** One organisation, for the Platform Super Admin (8 Dec 2026): branding,
 * status, Organisation Admins and its campuses as plain cards. No activity
 * analytics (no date filter, KPIs, activity table or charts). */
export default function OrganizationPage() {
  const { id } = useParams<{ id: string }>();
  const toast = useToast();
  const { data: org, error, reload } = usePlatformGet<OrganizationDetail>(`${PLATFORM_API}/organizations/${id}`);
  const admins = usePlatformGet<{ items: OrgAdmin[] }>(`${PLATFORM_API}/organizations/${id}/admins`);
  const [dialog, setDialog] = useState<OrgDialog>(null);
  const [inviting, setInviting] = useState(false);
  const [invite, setInvite] = useState<OrgInvite | null>(null);
  const [busy, setBusy] = useState<number | null>(null);

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!org) return <TableSkeleton rows={6} />;

  async function act(admin: OrgAdmin, action: "invite" | "deactivate" | "activate") {
    setBusy(admin.id);
    try {
      const result = await api.post<OrgInvite | OrgAdmin>(`${PLATFORM_API}/organizations/${id}/admins/${admin.id}/${action}`);
      if (action === "invite") setInvite(result as OrgInvite);
      else toast.success(`${admin.full_name} ${action === "deactivate" ? "deactivated and signed out" : "activated"}.`);
      admins.reload();
      reload();
    } catch (err) {
      toast.error(errorMessage(err, "That did not work."));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <Link href="/platform/organizations" className="inline-flex items-center gap-1.5 text-sm text-slate-600 hover:text-slate-900"><ArrowLeft size={15} aria-hidden /> Organisations</Link>
      <OrganizationHero org={org} eyebrow="Organisation" actions={<>
        <Button variant="secondary" icon={<Pencil size={15} />} onClick={() => setDialog({ mode: "edit", org })}>Rename</Button>
        {org.is_active
          ? <Button variant="danger" icon={<PowerOff size={15} />} onClick={() => setDialog({ mode: "deactivate", org })}>Deactivate</Button>
          : <Button icon={<Power size={15} />} onClick={() => setDialog({ mode: "activate", org })}>Activate</Button>}
      </>} />

      <div className="grid gap-6 xl:grid-cols-2">
        <Section title="Organisation Admins" description="They sign in at /organisation/login and see only this organisation."
          action={org.is_active ? <Button size="sm" variant="secondary" icon={<UserPlus size={15} />} onClick={() => setInviting(true)}>Invite admin</Button> : undefined}>
          {admins.error ? <p className="px-5 py-5 text-sm text-red-700">{admins.error}</p> : !admins.data ? <TableSkeleton rows={2} />
            : admins.data.items.length === 0 ? <p className="px-5 py-5 text-sm text-slate-500">No Organisation Admin yet.</p> : (
              <ul className="divide-y divide-slate-100" data-org-admins>{admins.data.items.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-slate-900">{a.full_name}</span>
                    <span className="block truncate text-xs text-slate-500">{a.email} · {a.password_set ? `last sign-in ${formatDateTime(a.last_login_at)}` : "invitation not accepted yet"}</span>
                  </span>
                  <Badge tone={!a.is_active ? "neutral" : a.password_set ? "success" : "warning"} dot>
                    {!a.is_active ? "Deactivated" : a.password_set ? "Active" : "Invited"}
                  </Badge>
                  <span className="flex gap-1">
                    {a.is_active && !a.password_set && org.is_active && (
                      <Button size="sm" variant="ghost" icon={<Link2 size={14} />} loading={busy === a.id} onClick={() => void act(a, "invite")}>New link</Button>)}
                    {a.is_active
                      ? <Button size="sm" variant="ghost" icon={<PowerOff size={14} />} disabled={busy === a.id} onClick={() => void act(a, "deactivate")}>Deactivate</Button>
                      : <Button size="sm" variant="ghost" icon={<Power size={14} />} disabled={busy === a.id} onClick={() => void act(a, "activate")}>Activate</Button>}
                  </span>
                </li>
              ))}</ul>
            )}
        </Section>
        <BrandingSection owner="organizations" id={org.id} name={org.name} media={org.media} onChange={reload} migration="b8e2d4f6a1c3"
          description="Shown on the organisation's cards and its Organisation Admins' overview. Campus images are separate." />
      </div>

      <Section title="Campuses" description="Open a campus to manage its details, images and Campus Admin.">
        {org.campuses.length === 0 ? <EmptyState compact icon={Building2} title="No campuses yet" /> : (
          <ul className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3" data-org-campuses>
            {org.campuses.map((c) => (
              <BrandCard key={c.id} owner="campuses" id={c.id} name={c.name} code={c.code} active={c.is_active} media={c.media}
                href={`/platform/campuses/${c.id}`} data-campus-card={c.code} />
            ))}
          </ul>
        )}
      </Section>

      <OrganizationDialogs dialog={dialog} onClose={() => setDialog(null)} onSaved={() => { setDialog(null); reload(); }} />
      {inviting && <InviteAdminDialog organizationId={org.id} organizationName={org.name} onClose={() => setInviting(false)}
        onInvited={(issued) => { setInviting(false); setInvite(issued); admins.reload(); reload(); }} />}
      <InviteLinkDialog invite={invite} onClose={() => setInvite(null)} />
    </div>
  );
}

function InviteAdminDialog({ organizationId, organizationName, onClose, onInvited }: {
  organizationId: number; organizationName: string; onClose: () => void; onInvited: (invite: OrgInvite) => void;
}) {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const ready = fullName.trim().length >= 2 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());

  async function save() {
    setBusy(true);
    setProblem("");
    try {
      onInvited(await api.post<OrgInvite>(`${PLATFORM_API}/organizations/${organizationId}/admins`, { full_name: fullName.trim(), email: email.trim() }));
    } catch (err) {
      setProblem(errorMessage(err, "The invitation could not be created."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={() => !busy && onClose()} dismissible={!busy} size="md" title={`Invite an Organisation Admin to ${organizationName}`}
      description="A new account with no password is created. You get a single-use setup link to send them; they choose their own password."
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button loading={busy} disabled={!ready} onClick={() => void save()}>Create invitation</Button></>}>
      {problem && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">{problem}</p>}
      <div className="space-y-4" data-invite-admin>
        <Field label="Full name" required>{({ id }) => <TextInput id={id} value={fullName} maxLength={150} onChange={(e) => setFullName(e.target.value)} data-autofocus />}</Field>
        <Field label="Email" required hint="Must not already have an account (campus or platform).">
          {({ id, describedBy }) => <TextInput id={id} type="email" aria-describedby={describedBy} value={email} onChange={(e) => setEmail(e.target.value)} />}
        </Field>
      </div>
    </Modal>
  );
}
