"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Building2, ClipboardList, Users, UtensilsCrossed } from "lucide-react";

import { n, type OrganizationDetail, type Period } from "@/lib/platform";
import BarList from "@/components/charts/BarList";
import { EmptyState } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";
import { BrandBanner } from "./BrandCard";
import { ActiveBadge, Kpi, PeriodFilter, Section } from "./parts";

/** An organisation's branded header: cover photo, logo, name, code, status. */
export function OrganizationHero({ org, eyebrow, actions }: { org: OrganizationDetail; eyebrow: string; actions?: ReactNode }) {
  return (
    <header className="space-y-4" data-organization={org.code}>
      <BrandBanner owner="organizations" id={org.id} name={org.name} media={org.media} size="hero" />
      <div className="flex flex-col gap-4 border-b border-slate-200/80 pt-8 pb-6 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold tracking-[0.14em] text-slate-500 uppercase">{eyebrow}</p>
          <h1 className="mt-1.5 text-[1.75rem] leading-[1.15] font-semibold tracking-[-0.02em] text-balance text-slate-900 sm:text-[2rem]">{org.name}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span className="font-mono text-xs tracking-wide text-slate-500">{org.code}</span>
            <ActiveBadge active={org.is_active} />
            <span>{n(org.totals.campuses)} campus{org.totals.campuses === 1 ? "" : "es"}, {n(org.totals.active_campuses)} active</span>
          </div>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
    </header>
  );
}

/** How the organisation's campuses are operating in a period: operational
 * counts only (the API sends no campus financial figure). */
export function OrganizationActivity({ org, period, onPeriod, campusesHref }: {
  org: OrganizationDetail; period: Period; onPeriod: (p: Period) => void; campusesHref?: string;
}) {
  const t = org.totals;
  return (
    <>
      <PeriodFilter value={period} onChange={onPeriod} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <Kpi label="Campuses" value={n(t.campuses)} icon={Building2} note={`${n(t.active_campuses)} active`} />
        <Kpi label="Active campus users" value={n(t.active_users)} icon={Users} note="Admins, managers and staff" />
        <Kpi label="People served" value={n(t.headcount)} icon={Users} tone="accent" note="Headcount records in period" />
        <Kpi label="Consumption records" value={n(t.consumption_records)} icon={UtensilsCrossed} note={`${n(t.waste_entries)} food waste entries`} />
        <Kpi label="Open tasks" value={n(t.open_tasks)} icon={ClipboardList} note="Open or in progress now" />
      </div>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Section title="Campus activity" description={`Counts for ${org.period.date_from} to ${org.period.date_to}; open tasks as of now.`}
          action={campusesHref ? <Link href={campusesHref} className="text-xs font-medium text-brand-700 hover:underline">All campuses</Link> : undefined}>
          {org.campuses.length === 0 ? <EmptyState compact icon={Building2} title="No campuses yet" /> : (
            <Table minWidth="600px">
              <THead><TR><TH>Campus</TH><TH>Status</TH><TH className="text-right">Users</TH><TH className="text-right">People served</TH><TH className="text-right">Consumption</TH><TH className="text-right">Waste</TH><TH className="text-right">Open tasks</TH></TR></THead>
              <TBody>{org.campuses.map((c) => (
                <TR key={c.id}>
                  <TD><Link href={`/platform/campuses/${c.id}`} className="font-semibold text-slate-900 hover:underline">{c.name}</Link>
                    <span className="block font-mono text-xs text-slate-500">{c.code}</span></TD>
                  <TD><ActiveBadge active={c.is_active} /></TD>
                  <TD className="text-right tabular-nums">{n(c.active_users)}</TD>
                  <TD className="text-right tabular-nums">{n(c.headcount)}</TD>
                  <TD className="text-right tabular-nums">{n(c.consumption_records)}</TD>
                  <TD className="text-right tabular-nums">{n(c.waste_entries)}</TD>
                  <TD className="text-right tabular-nums">{n(c.open_tasks)}</TD>
                </TR>
              ))}</TBody>
            </Table>
          )}
        </Section>
        <Section title="People served by campus">
          {t.headcount === 0 ? <EmptyState compact icon={Users} title="No headcount recorded in this period" /> : (
            <div className="px-5 py-4">
              <BarList color="var(--color-cat-1)" measureLabel="People served"
                rows={[...org.campuses].sort((a, b) => b.headcount - a.headcount).map((c) => ({
                  id: c.id, label: c.name, meta: c.code, value: c.headcount, display: n(c.headcount) }))} />
            </div>
          )}
        </Section>
      </div>
    </>
  );
}
