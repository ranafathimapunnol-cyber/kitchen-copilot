"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Plus } from "lucide-react";

import { api } from "@/lib/api/client";
import { errorMessage, formatDateTime } from "@/lib/payments";
import { PLATFORM_API, n, query, type CampusDetail, type Organization } from "@/lib/platform";
import Button from "@/components/ui/Button";
import Modal from "@/components/ui/Modal";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { PlatformHeader, usePlatformGet } from "@/components/platform/parts";
import BrandCard, { CardFacts, CardSkeletons } from "@/components/platform/BrandCard";
import { usePlatformUser } from "@/components/platform/PlatformShell";
import { SelectInput } from "@/components/ui/Field";
import { CampusFields, EMPTY_FORM, formBody, type CampusForm } from "@/components/platform/CampusForm";

/** Campuses as cards (logo, cover photo, name, code, status, location).
 * Organisation Admins see only their own organisation's campuses (API-scoped). */
export default function CampusesPage() {
  const router = useRouter();
  const toast = useToast();
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [search, setSearch] = useState("");
  const { data, error, reload } = usePlatformGet<{ items: CampusDetail[] }>(`${PLATFORM_API}/campuses${query({ status, q: search.trim() })}`);
  const manage = !usePlatformUser().organization_id;
  const { data: orgs } = usePlatformGet<{ items: Organization[] }>(manage ? `${PLATFORM_API}/organizations` : null);
  const [orgId, setOrgId] = useState("");
  const rows = (data?.items ?? []).filter((c) => !orgId || (orgId === "none" ? !c.organization_id : String(c.organization_id) === orgId));
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<CampusForm>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");

  async function register() {
    setSaving(true);
    setFormError("");
    try {
      const created = await api.post<CampusDetail>(`${PLATFORM_API}/campuses`, { ...formBody(form), code: form.code.trim() });
      toast.success(`${created.name} registered.`);
      setOpen(false);
      router.push(`/platform/campuses/${created.id}`);
    } catch (err) {
      setFormError(errorMessage(err, "The campus could not be registered."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <PlatformHeader eyebrow={manage ? "Platform" : "Your organisation"} title="Campuses"
        description="Every campus keeps its own users, records and logo. Deactivating a campus stops its users signing in; nothing is deleted."
        actions={<Button icon={<Plus size={16} />} onClick={() => { setForm(EMPTY_FORM); setFormError(""); setOpen(true); }}>Register campus</Button>} />
      <div className="flex flex-wrap items-center gap-3">
        <SearchInput label="Search campuses" value={search} onChange={setSearch} placeholder="Name or code" className="w-full sm:w-72" />
        <SegmentedControl label="Status" value={status} onChange={setStatus}
          options={[{ value: "all", label: "All" }, { value: "active", label: "Active" }, { value: "inactive", label: "Deactivated" }]} />
        {manage && orgs && (
          <SelectInput aria-label="Organisation" className="w-full sm:w-56" value={orgId} onChange={(e) => setOrgId(e.target.value)}>
            <option value="">All organisations</option>
            {orgs.items.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            <option value="none">Not assigned</option>
          </SelectInput>
        )}
      </div>
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <CardSkeletons label="Loading campuses" /> : rows.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white"><EmptyState icon={Building2} title="No campuses match" description="Change the filters or register a campus." /></div>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" data-campus-list>
          {rows.map((c) => (
            <BrandCard key={c.id} owner="campuses" id={c.id} name={c.name} code={c.code} active={c.is_active} media={c.media}
              href={`/platform/campuses/${c.id}`} data-campus-card={c.code}
              facts={<CardFacts items={[
                { label: "Location", value: c.address ? <span className="line-clamp-2" title={c.address}>{c.address}</span> : <span className="text-slate-400">Not recorded</span> },
                { label: "Active users", value: n(c.users.active) },
                ...(manage ? [{ label: "Organisation", value: c.organization_name ?? <span className="text-slate-400">Not assigned</span> }] : []),
              ]} />}
              footer={<div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <span className="flex items-center gap-2">{c.users.ADMIN === 0 && c.is_active ? <span className="font-semibold text-red-700">No campus Admin</span> : `${n(c.users.ADMIN)} campus Admin${c.users.ADMIN === 1 ? "" : "s"}`}</span>
                <span>Last activity {formatDateTime(c.last_activity_at)}</span>
              </div>} />
          ))}
        </ul>
      )}

      <Modal open={open} onClose={() => !saving && setOpen(false)} title="Register a campus" size="lg" dismissible={!saving}
        description="The campus starts active with no users. Invite its first Admin from the campus page."
        footer={<><Button variant="secondary" onClick={() => setOpen(false)} disabled={saving}>Cancel</Button>
          <Button loading={saving} disabled={form.name.trim().length < 2 || !/^[A-Za-z0-9_-]{2,30}$/.test(form.code.trim())} onClick={register}>Register campus</Button></>}>
        {formError && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">{formError}</p>}
        <CampusFields form={form} setForm={setForm} withCode organizations={orgs?.items} />
      </Modal>
    </div>
  );
}
