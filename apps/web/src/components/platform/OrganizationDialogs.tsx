"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ImageOff, ImagePlus, Trash2 } from "lucide-react";

import { api, apiRequest } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import { MEDIA_SPECS, PLATFORM_API, logoProblem, type OrgInvite, type Organization } from "@/lib/platform";
import Button from "@/components/ui/Button";
import { Field, TextArea, TextInput } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

export type OrgDialog = { mode: "add" } | { mode: "edit" | "deactivate" | "activate"; org: Organization } | null;

const CODE = /^[A-Za-z0-9_-]{2,30}$/;

/** Add, rename, deactivate or activate an organisation. Only an
 * all-organisations administrator is offered these (the API enforces it). */
export default function OrganizationDialogs({ dialog, onClose, onSaved }: {
  dialog: OrgDialog; onClose: () => void; onSaved: (org: Organization, invite?: OrgInvite | null) => void;
}) {
  if (!dialog) return null;
  const key = dialog.mode === "add" ? "add" : `${dialog.mode}-${dialog.org.id}`;
  return <Body key={key} dialog={dialog} onClose={onClose} onSaved={onSaved} />;
}

function Body({ dialog, onClose, onSaved }: {
  dialog: NonNullable<OrgDialog>; onClose: () => void; onSaved: (org: Organization, invite?: OrgInvite | null) => void;
}) {
  const toast = useToast();
  const org = dialog.mode === "add" ? null : dialog.org;
  const [name, setName] = useState(org?.name ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function run(request: () => Promise<Organization>, done: (o: Organization) => string) {
    setBusy(true);
    setProblem("");
    try {
      const saved = await request();
      toast.success(done(saved));
      onSaved(saved);
    } catch (err) {
      setProblem(errorMessage(err, "That did not work."));
    } finally {
      setBusy(false);
    }
  }

  const close = () => !busy && onClose();
  const cancel = <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>;
  const error = problem && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">{problem}</p>;
  const nameOk = name.trim().length >= 2 && name.trim().length <= 150;

  if (dialog.mode === "add") return <AddOrganization onClose={onClose} onSaved={onSaved} />;

  if (dialog.mode === "deactivate" && org) {
    return (
      <Modal open onClose={close} dismissible={!busy} size="sm" title={`Deactivate ${org.name}?`}
        description="Its Organisation Admins are signed out and cannot use the platform until it is activated again. Its campuses keep working; deactivate a campus separately. Nothing is deleted."
        footer={<>{cancel}<Button variant="danger" loading={busy} disabled={reason.trim().length < 3}
          onClick={() => run(() => api.post<Organization>(`${PLATFORM_API}/organizations/${org.id}/deactivate`, { reason: reason.trim() }), (o) => `${o.name} deactivated.`)}>Deactivate</Button></>}>
        {error}
        <Field label="Reason" required hint="At least 3 characters; kept in the platform audit log.">
          {({ id, describedBy }) => <TextArea id={id} aria-describedby={describedBy} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-autofocus />}
        </Field>
      </Modal>
    );
  }

  if (dialog.mode === "activate" && org) {
    return (
      <Modal open onClose={close} dismissible={!busy} size="sm" title={`Activate ${org.name}?`}
        description="Its Organisation Admins can sign in again."
        footer={<>{cancel}<Button loading={busy}
          onClick={() => run(() => api.post<Organization>(`${PLATFORM_API}/organizations/${org.id}/activate`), (o) => `${o.name} activated.`)}>Activate</Button></>}>
        {error}
      </Modal>
    );
  }

  return (
    <Modal open onClose={close} dismissible={!busy} size="md" title={`Rename ${org?.name ?? ""}`}
      description="The code stays the same; campuses and admins are unchanged."
      footer={<>{cancel}<Button loading={busy} disabled={!nameOk || !org}
        onClick={() => org && run(() => api.patch<Organization>(`${PLATFORM_API}/organizations/${org.id}`, { name: name.trim() }), (o) => `${o.name} saved.`)}>
        Save</Button></>}>
      {error}
      <div className="space-y-4" data-org-dialog>
        <Field label="Organisation name" required hint="2 to 150 characters; must be unique.">
          {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} value={name} maxLength={150} onChange={(e) => setName(e.target.value)} data-autofocus />}
        </Field>
      </div>
    </Modal>
  );
}

type Picked = { file: File; url: string } | null;

/** Add an organisation with, optionally, its first Organisation Admin (sent
 * a setup link, never a password) and its logo and cover photo. The images
 * are uploaded after the organisation is saved; a failed image does not undo
 * the organisation. */
function AddOrganization({ onClose, onSaved }: { onClose: () => void; onSaved: (org: Organization, invite?: OrgInvite | null) => void }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [withAdmin, setWithAdmin] = useState(true);
  const [adminName, setAdminName] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [images, setImages] = useState<{ logo: Picked; photo: Picked }>({ logo: null, photo: null });
  const [imageError, setImageError] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const inputs = { logo: useRef<HTMLInputElement>(null), photo: useRef<HTMLInputElement>(null) };
  useEffect(() => () => { Object.values(images).forEach((p) => p && URL.revokeObjectURL(p.url)); }, [images]);

  const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(adminEmail.trim());
  const ready = name.trim().length >= 2 && CODE.test(code.trim()) && (!withAdmin || (adminName.trim().length >= 2 && emailOk));
  const pickedAny = useMemo(() => !!(images.logo || images.photo), [images]);

  function choose(kind: "logo" | "photo", file: File | undefined) {
    if (inputs[kind].current) inputs[kind].current.value = "";
    if (!file) return;
    const bad = logoProblem(file);
    setImageError(bad ?? "");
    if (!bad) setImages((current) => ({ ...current, [kind]: { file, url: URL.createObjectURL(file) } }));
  }

  async function save() {
    setBusy(true);
    setProblem("");
    let created: Organization & { invite?: OrgInvite | null };
    try {
      created = await api.post(`${PLATFORM_API}/organizations`, {
        name: name.trim(), code: code.trim(),
        admin: withAdmin ? { full_name: adminName.trim(), email: adminEmail.trim() } : null,
      });
    } catch (err) {
      setProblem(errorMessage(err, "The organisation could not be added."));
      setBusy(false);
      return;
    }
    const failed: string[] = [];
    for (const kind of ["logo", "photo"] as const) {
      const picked = images[kind];
      if (!picked) continue;
      try {
        const form = new FormData();
        form.append("file", picked.file);
        await apiRequest(`${PLATFORM_API}/organizations/${created.id}/media/${kind}`, { method: "PUT", body: form });
      } catch (err) {
        failed.push(`${MEDIA_SPECS[kind].label}: ${errorMessage(err, "upload failed")}`);
      }
    }
    setBusy(false);
    if (failed.length) toast.error(`${created.name} was added, but ${failed.join("; ")}`);
    else toast.success(`${created.name} added.`);
    onSaved(created, created.invite ?? null);
  }

  return (
    <Modal open onClose={() => !busy && onClose()} dismissible={!busy} size="lg" title="Add organisation"
      description="An organisation groups campuses. Its Organisation Admin sets their own password from a single-use link."
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button loading={busy} disabled={!ready} onClick={() => void save()}>Add organisation</Button></>}>
      {problem && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">{problem}</p>}
      <div className="space-y-6" data-org-dialog>
        <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_12rem]">
          <Field label="Organisation name" required hint="2 to 150 characters; must be unique.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} value={name} maxLength={150} onChange={(e) => setName(e.target.value)} data-autofocus />}
          </Field>
          <Field label="Code" required hint="Letters, digits, - or _. Fixed once created.">
            {({ id, describedBy }) => <TextInput id={id} aria-describedby={describedBy} value={code} maxLength={30} onChange={(e) => setCode(e.target.value.toUpperCase())} />}
          </Field>
        </div>

        <fieldset className="space-y-3 rounded-xl border border-slate-200 p-4">
          <legend className="px-1 text-sm font-semibold text-slate-900">Organisation Admin</legend>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={withAdmin} onChange={(e) => setWithAdmin(e.target.checked)} className="h-4 w-4 rounded border-slate-300" />
            Invite the first Organisation Admin now
          </label>
          {withAdmin && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Full name" required>{({ id }) => <TextInput id={id} value={adminName} maxLength={150} onChange={(e) => setAdminName(e.target.value)} />}</Field>
              <Field label="Email" required hint="Must not already have an account.">
                {({ id, describedBy }) => <TextInput id={id} type="email" aria-describedby={describedBy} value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} />}
              </Field>
            </div>
          )}
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-sm font-semibold text-slate-900">Logo and cover photo <span className="font-normal text-slate-500">(optional)</span></legend>
          <div className="grid gap-4 sm:grid-cols-2">
            {(["logo", "photo"] as const).map((kind) => (
              <div key={kind} className="flex items-center gap-3">
                <span className={kind === "logo" ? "flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50"
                  : "flex h-16 w-28 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50"} data-pick-preview={kind}>
                  {images[kind]
                    // eslint-disable-next-line @next/next/no-img-element -- local preview of the chosen file
                    ? <img src={images[kind]!.url} alt={`${MEDIA_SPECS[kind].label} preview`} className={kind === "logo" ? "h-full w-full object-contain p-1" : "h-full w-full object-cover"} />
                    : <ImageOff size={18} aria-hidden className="text-slate-400" />}
                </span>
                <div className="min-w-0 space-y-1.5">
                  <p className="text-sm font-medium text-slate-800">{MEDIA_SPECS[kind].label}</p>
                  <input ref={inputs[kind]} type="file" accept="image/png,image/jpeg,image/webp" className="sr-only"
                    aria-label={`Choose ${MEDIA_SPECS[kind].label.toLowerCase()}`} onChange={(e) => choose(kind, e.target.files?.[0])} />
                  <div className="flex gap-1.5">
                    <Button size="sm" variant="secondary" icon={<ImagePlus size={14} />} onClick={() => inputs[kind].current?.click()} disabled={busy}>
                      {images[kind] ? "Change" : "Choose"}
                    </Button>
                    {images[kind] && <Button size="sm" variant="ghost" icon={<Trash2 size={14} />} disabled={busy}
                      onClick={() => setImages((c) => ({ ...c, [kind]: null }))}>Remove</Button>}
                  </div>
                </div>
              </div>
            ))}
          </div>
          <p className="text-xs text-slate-500">PNG, JPEG or WebP, up to 5 MB each. Images are resized and their metadata removed.{pickedAny ? " They upload after the organisation is saved." : ""}</p>
          {imageError && <p className="text-sm text-red-700" role="alert">{imageError}</p>}
        </fieldset>
      </div>
    </Modal>
  );
}
