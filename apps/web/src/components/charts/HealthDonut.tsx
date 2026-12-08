"use client";

import { useState } from "react";
import Link from "next/link";

import { healthShares } from "@/lib/dashboardAnalytics";

const SEGMENTS = [
  { key: "in_stock", label: "In stock", color: "var(--color-emerald-600)" },
  { key: "low_stock", label: "Low stock", color: "var(--color-amber-500)" },
  { key: "out_of_stock", label: "Out of stock", color: "var(--color-red-600)" },
] as const;

/**
 * Inventory health as a ring with a labelled legend (status colours always
 * come with their label and count, never colour alone). Segments are
 * separated by a surface gap; hover or focus highlights one.
 */
export default function HealthDonut({ health, href }: {
  health: { in_stock: number; low_stock: number; out_of_stock: number; items: number }; href?: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const shares = healthShares(health);
  const values = [health.in_stock, health.low_stock, health.out_of_stock];
  const r = 52;
  const c = 2 * Math.PI * r;
  const lengths = values.map((v) => (v / Math.max(health.items, 1)) * c);
  const offsets = lengths.map((_, i) => lengths.slice(0, i).reduce((t, l) => t + l, 0));
  const shown = values.filter(Boolean).length;

  return (
    <div className="flex flex-col items-center gap-4">
      <div className="relative h-36 w-36 shrink-0">
        <svg viewBox="0 0 130 130" className="h-36 w-36 -rotate-90" role="img"
          aria-label={`Inventory health: ${SEGMENTS.map((s, i) => `${s.label} ${values[i]}`).join(", ")} of ${health.items} items`}>
          <circle cx="65" cy="65" r={r} fill="none" stroke="var(--color-slate-100)" strokeWidth="16" />
          {SEGMENTS.map((s, i) => {
            if (values[i] <= 0) return null;
            const gap = shown > 1 ? Math.min(3, lengths[i] / 2) : 0;   // surface gap between segments
            return (
              <circle key={s.key} cx="65" cy="65" r={r} fill="none" stroke={s.color} strokeWidth={active === i ? 19 : 16}
                strokeDasharray={`${Math.max(0, lengths[i] - gap)} ${c}`} strokeDashoffset={-offsets[i]}
                opacity={active === null || active === i ? 1 : 0.45} className="transition-[opacity,stroke-width] duration-150" />
            );
          })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="font-display text-2xl text-slate-900 tabular-nums">{active === null ? health.items : values[active]}</span>
          <span className="text-[11px] text-slate-500">{active === null ? "active items" : SEGMENTS[active].label.toLowerCase()}</span>
        </div>
      </div>
      <ul className="w-full min-w-0 space-y-2">
        {SEGMENTS.map((s, i) => (
          <li key={s.key}>
            <button type="button" onPointerEnter={() => setActive(i)} onPointerLeave={() => setActive(null)}
              onFocus={() => setActive(i)} onBlur={() => setActive(null)}
              className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-sm hover:bg-slate-50">
              <span className="inline-flex items-center gap-2 whitespace-nowrap"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />{s.label}</span>
              <span className="tabular-nums text-slate-700"><span className="font-semibold text-slate-900">{values[i]}</span>
                <span className="ml-1.5 text-xs text-slate-500">{shares[i]}%</span></span>
            </button>
          </li>
        ))}
        {href && <li><Link href={href} className="block px-2 pt-1 text-xs font-medium text-brand-700 hover:underline">Open inventory reports →</Link></li>}
      </ul>
    </div>
  );
}
