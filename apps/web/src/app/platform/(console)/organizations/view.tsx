"use client";

import { useMemo, useState } from "react";
import { Landmark, Plus } from "lucide-react";

import { PLATFORM_API, n, type OrgInvite, type Organization } from "@/lib/platform";
import Button from "@/components/ui/Button";
import SearchInput from "@/components/ui/SearchInput";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState } from "@/components/ui/States";
import { cn } from "@/components/ui/cn";
import BrandCard, { CardFacts, CardSkeletons } from "@/components/platform/BrandCard";
import InviteLinkDialog from "@/components/platform/InviteLinkDialog";
import OrganizationDialogs, { type OrgDialog } from "@/components/platform/OrganizationDialogs";
import { PlatformHeader, usePlatformGet } from "@/components/platform/parts";

/** Organisations (Platform Super Admin, 7 Dec 2026): one card per
 * organisation with its logo, cover photo, name, code, status and how many
 * Organisation Admins and campuses it has. No campus is listed here. */
export default function OrganizationsPage() {
  const { data, error, loading, reload } = usePlatformGet<{ items: Organization[] }>(`${PLATFORM_API}/organizations`);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [dialog, setDialog] = useState<OrgDialog>(null);
  const [invite, setInvite] = useState<OrgInvite | null>(null);

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data?.items ?? []).filter((o) => (status === "all" || o.is_active === (status === "active"))
      && (!q || o.name.toLowerCase().includes(q) || o.code.toLowerCase().includes(q)));
  }, [data, search, status]);
  const add = <Button icon={<Plus size={16} />} onClick={() => setDialog({ mode: "add" })}>Add organisation</Button>;

  return (
    <div className="space-y-6">
      <PlatformHeader eyebrow="Platform" title="Organisations"
        description="Each organisation groups its campuses and is run by its Organisation Admins. Open one to manage its branding and admins."
        actions={add} />

      <div className="flex flex-wrap items-center gap-3">
        <SearchInput label="Search organisations" value={search} onChange={setSearch} placeholder="Name or code" className="w-full sm:w-72" />
        <SegmentedControl label="Status" value={status} onChange={setStatus}
          options={[{ value: "all", label: "All" }, { value: "active", label: "Active" }, { value: "inactive", label: "Deactivated" }]} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <CardSkeletons label="Loading organisations" /> : data.items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white">
          <EmptyState icon={Landmark} title="No organisations yet" description="Add the first organisation and invite its Organisation Admin." action={add} />
        </div>
      ) : rows.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white"><EmptyState compact icon={Landmark} title="No organisation matches" description="Change the search or status filter." /></div>
      ) : (
        <ul className={cn("grid gap-4 sm:grid-cols-2 xl:grid-cols-3", loading && "opacity-60 transition-opacity")} data-org-cards>
          {rows.map((o) => (
            <BrandCard key={o.id} owner="organizations" id={o.id} name={o.name} code={o.code} active={o.is_active} media={o.media}
              href={`/platform/organizations/${o.id}`} data-org-card={o.code}
              facts={<CardFacts items={[
                { label: "Organisation Admins", value: n(o.admin_count) },
                { label: "Campuses", value: n(o.campus_count) },
              ]} />} />
          ))}
        </ul>
      )}

      <OrganizationDialogs dialog={dialog} onClose={() => setDialog(null)}
        onSaved={(_org, issued) => { setDialog(null); reload(); if (issued) setInvite(issued); }} />
      <InviteLinkDialog invite={invite} onClose={() => setInvite(null)} />
    </div>
  );
}
