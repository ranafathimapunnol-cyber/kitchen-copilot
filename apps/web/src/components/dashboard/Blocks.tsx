"use client";

import type { ElementType, ReactNode } from "react";
import Link from "next/link";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";

import type { Change } from "@/lib/operationsData";
import { STATUS } from "@/components/charts/DonutChart";
import { cn } from "@/components/ui/cn";

/** Building blocks of the home dashboard (7 Dec 2026). */

export type Health = "good" | "warning" | "critical" | "neutral";
export type May = (href: string) => boolean;

const HEALTH_TEXT: Record<Health, string> = { good: "On track", warning: "Watch", critical: "Action needed", neutral: "Info" };
const HEALTH_RING: Record<Health, string> = {
  good: "", neutral: "", warning: "ring-1 ring-amber-200/80", critical: "ring-1 ring-red-200/80",
};

export function Dot({ health }: { health: Health }) {
  return <span aria-hidden className="mt-0.5 h-2.5 w-2.5 shrink-0 rounded-full ring-4 ring-white" style={{ background: STATUS[health] }} />;
}

/** A real comparison with the previous period of the same length, or nothing.
 * `better` says which direction is good news (waste down, for example). */
export function Delta({ change, better = "neutral", label }: { change: Change | undefined; better?: "up" | "down" | "neutral"; label: string }) {
  if (!change || change.percent === null) return null;
  const pct = Number(change.percent);
  const up = pct > 0, flat = pct === 0;
  const good = flat || better === "neutral" ? null : (better === "up") === up;
  const Icon = flat ? Minus : up ? ArrowUpRight : ArrowDownRight;
  return (
    <span title={`Previous ${label}: ${change.previous}`}
      className={cn("inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[11px] font-semibold tabular-nums",
        good === null ? "bg-slate-100 text-slate-600" : good ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700")}>
      <Icon size={12} aria-hidden />{flat ? "0%" : `${Math.abs(pct)}%`}
      <span className="sr-only">{up ? "up" : flat ? "unchanged" : "down"} on the previous {label}</span>
    </span>
  );
}

export function Kpi({ label, value, note, icon: Icon, href, may, health = "neutral", change, better, tone = "brand" }: {
  label: string; value: string; note: ReactNode; icon: ElementType; href: string; may: May; health?: Health;
  change?: Change; better?: "up" | "down" | "neutral"; tone?: "brand" | "amber" | "red" | "slate";
}) {
  const chip = { brand: "bg-brand-50 text-brand-700", amber: "bg-amber-50 text-amber-700", red: "bg-red-50 text-red-700",
    slate: "bg-slate-100 text-slate-600" }[tone];
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <p className="text-[12.5px] leading-tight font-medium text-slate-500">{label}</p>
        <span className={cn("flex h-8 w-8 shrink-0 items-center justify-center rounded-xl", chip)}><Icon size={16} aria-hidden /></span>
      </div>
      <div className="mt-2.5 flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <p className="text-[26px] leading-none font-semibold tracking-tight text-slate-900 tabular-nums">{value}</p>
        <Delta change={change} better={better} label="period" />
      </div>
      <p className={cn("mt-2 truncate text-xs", health === "critical" ? "font-medium text-red-700" : health === "warning" ? "text-amber-700" : "text-slate-500")}>{note}</p>
    </>
  );
  const className = cn("group block rounded-2xl border border-slate-200/80 bg-white p-4 shadow-xs transition-all", HEALTH_RING[health]);
  return may(href)
    ? <Link href={href} className={cn(className, "hover:-translate-y-0.5 hover:shadow-card")} data-kpi={label}>{body}</Link>
    : <div className={className} data-kpi={label}>{body}</div>;
}

export function SectionTitle({ title, description, id }: { title: string; description?: string; id?: string }) {
  return (
    <div className="flex items-end justify-between gap-3 pt-2" id={id}>
      <div>
        <h2 className="text-[17px] font-semibold tracking-tight text-slate-900">{title}</h2>
        {description && <p className="mt-0.5 text-[13px] text-slate-500">{description}</p>}
      </div>
    </div>
  );
}

export function Panel({ title, subtitle, href, may, className, flush, actions, children, ...rest }: {
  title: string; subtitle?: string; href?: string; may?: May; className?: string; flush?: boolean; actions?: ReactNode;
  children: ReactNode; [key: `data-${string}`]: string | undefined;
}) {
  return (
    <section {...rest} className={cn("flex min-w-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs", className)}>
      <div className={cn("flex items-start justify-between gap-3 px-5 pt-4", flush ? "pb-3" : "pb-2")}>
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold text-slate-900">{title}</h3>
          {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {actions}
          {href && may?.(href) && (
            <Link href={href} aria-label={`Open ${title}`} className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700">
              <ArrowUpRight size={15} aria-hidden />
            </Link>
          )}
        </div>
      </div>
      <div className={cn("flex-1", flush ? "border-t border-slate-100" : "px-5 pb-5")}>{children}</div>
    </section>
  );
}

/** A chart card: title, one-line description, the chart, or a plain empty
 * message when the period has nothing to draw. */
export function ChartCard({ title, subtitle, href, may, empty, emptyText, className, actions, footer, children }: {
  title: string; subtitle: string; href?: string; may: May; empty: boolean; emptyText: string; className?: string;
  actions?: ReactNode; footer?: ReactNode; children: ReactNode;
}) {
  return (
    <Panel title={title} subtitle={subtitle} href={href} may={may} className={className} actions={actions} data-chart={title}>
      {empty ? (
        <div className="flex h-full min-h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 px-4 py-8 text-center text-sm text-slate-500">
          {emptyText}
        </div>
      ) : <div className="kc-rise">{children}</div>}
      {footer && <div className="mt-4 border-t border-slate-100 pt-3">{footer}</div>}
    </Panel>
  );
}

/** Small toggle chips above a chart (series or measure), keyboard friendly. */
export function Chips<T extends string>({ value, onChange, options, label }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg bg-slate-100 p-0.5">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={cn("rounded-md px-2 py-1 text-[11.5px] font-medium transition-colors",
            value === o.value ? "bg-white text-slate-900 shadow-xs" : "text-slate-500 hover:text-slate-800")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Fact({ label, value, tone }: { label: string; value: string; tone?: "danger" | "warning" }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-slate-500">{label}</dt>
      <dd className={cn("mt-0.5 truncate text-sm font-semibold tabular-nums", tone === "danger" ? "text-red-700" : tone === "warning" ? "text-amber-700" : "text-slate-900")}>{value}</dd>
    </div>
  );
}

export function StatusRow({ icon: Icon, label, value, detail, health, href, may }: {
  icon: ElementType; label: string; value: string; detail: string; health: Health; href: string; may: May;
}) {
  const body = (
    <>
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500"><Icon size={15} aria-hidden /></span>
      <span className="min-w-0 flex-1">
        <span className="block text-[13px] font-semibold text-slate-800">{label}</span>
        <span className="block truncate text-xs text-slate-500">{detail}</span>
      </span>
      <span className="hidden w-28 shrink-0 items-center gap-1.5 text-xs text-slate-500 sm:inline-flex"><Dot health={health} />{HEALTH_TEXT[health]}</span>
      <span className="w-32 shrink-0 text-right text-[13px] font-semibold text-slate-900 tabular-nums">{value}</span>
    </>
  );
  const className = "flex items-center gap-3 px-5 py-3";
  return (
    <li data-status={label}>
      {may(href) ? <Link href={href} className={cn(className, "transition-colors hover:bg-slate-50")}>{body}</Link> : <div className={className}>{body}</div>}
    </li>
  );
}

export function ListPanel({ title, icon: Icon, href, may, empty, children }: {
  title: string; icon: ElementType; href: string; may: May; empty: string; children: ReactNode[];
}) {
  return (
    <section className="min-w-0 overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs">
      <div className="flex items-center justify-between gap-3 px-5 pt-4 pb-3">
        <h3 className="flex items-center gap-2 text-[15px] font-semibold text-slate-900"><Icon size={16} aria-hidden className="text-slate-400" />{title}</h3>
        {may(href) && <Link href={href} className="text-xs font-medium text-brand-700 hover:underline">View all</Link>}
      </div>
      {children.length === 0 ? <p className="border-t border-slate-100 px-5 py-6 text-sm text-slate-500">{empty}</p>
        : <ul className="divide-y divide-slate-100 border-t border-slate-100">{children}</ul>}
    </section>
  );
}

export function Row({ href, may, children }: { href: string; may: May; children: ReactNode }) {
  const className = "flex items-center gap-3 px-5 py-2.5";
  return <li>{may(href) ? <Link href={href} className={cn(className, "hover:bg-slate-50")}>{children}</Link>
    : <div className={className}>{children}</div>}</li>;
}

export function TablePanel({ title, icon: Icon, href, may, empty, head, rows }: {
  title: string; icon: ElementType; href: string; may: May; empty: string; head: string[];
  rows: { key: string | number; href: string; cells: ReactNode[] }[];
}) {
  return (
    <section className="min-w-0 overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs" data-table-panel={title}>
      <div className="flex items-center justify-between gap-3 px-5 pt-4 pb-3">
        <h3 className="flex items-center gap-2 text-[15px] font-semibold text-slate-900"><Icon size={16} aria-hidden className="text-slate-400" />{title}</h3>
        {may(href) && <Link href={href} className="text-xs font-medium text-brand-700 hover:underline">View all</Link>}
      </div>
      {rows.length === 0 ? <p className="border-t border-slate-100 px-5 py-6 text-sm text-slate-500">{empty}</p> : (
        <div className="overflow-x-auto border-t border-slate-100">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-slate-50/70 text-xs text-slate-500">
              <tr>{head.map((h, i) => <th key={h} scope="col" className={cn("px-3 py-2 font-medium first:pl-5 last:pr-5", i === head.length - 1 && "text-right")}>{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r) => (
                <tr key={r.key} className="text-slate-600 hover:bg-slate-50/70">
                  {r.cells.map((cell, i) => (
                    <td key={i} className={cn("px-3 py-2.5 align-top first:pl-5 last:pr-5", i === r.cells.length - 1 && "text-right whitespace-nowrap", i === 0 && "max-w-[14rem] truncate")}>
                      {i === 0 && may(r.href) ? <Link href={r.href} className="hover:underline">{cell}</Link> : cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
