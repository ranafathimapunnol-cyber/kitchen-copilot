"use client";

import { useState } from "react";

import { cn } from "@/components/ui/cn";

export type DonutSlice = { key: string; label: string; value: number; color: string };

/** The categorical palette (globals.css --color-cat-*), in its fixed order.
 * A slice's colour follows its position in the caller's own stable order,
 * never its rank, so a filter never repaints the others. */
export const CATEGORICAL = Array.from({ length: 8 }, (_, i) => `var(--color-cat-${i + 1})`);

/** Status colours: reserved for states, always shown with their label. */
export const STATUS = {
  good: "var(--color-status-good)",
  warning: "var(--color-status-warning)",
  critical: "var(--color-status-critical)",
  neutral: "var(--color-slate-300)",
} as const;

/**
 * A donut with a labelled legend: every slice's name, value and share are
 * text beside its colour (identity is never colour alone, and the values
 * relieve the lighter hues' low contrast). Slices are separated by a 2px
 * surface gap; hovering or focusing a slice or its legend row highlights it
 * and shows its figures in the middle. More than 8 slices: callers fold the
 * rest into "Other".
 */
export default function DonutChart({
  slices,
  ariaLabel,
  formatValue = (v) => v.toLocaleString("en-IN"),
  centerLabel = "Total",
  centerValue,
  emptyText = "Nothing to show for this period.",
  size = 156,
  layout = "stack",
}: {
  slices: DonutSlice[];
  ariaLabel: string;
  formatValue?: (value: number) => string;
  centerLabel?: string;
  /** Text in the middle; defaults to the formatted total. */
  centerValue?: string;
  emptyText?: string;
  size?: number;
  /** "side": legend beside the ring from the sm breakpoint (wide panels). */
  layout?: "stack" | "side";
}) {
  const [active, setActive] = useState<number | null>(null);
  const shown = slices.filter((s) => s.value > 0);
  const total = shown.reduce((t, s) => t + s.value, 0);

  if (total <= 0) {
    return (
      <div className="flex h-44 flex-col items-center justify-center gap-3 text-center text-sm text-slate-500" data-donut-empty>
        <svg viewBox="0 0 40 40" className="h-14 w-14" aria-hidden>
          <circle cx="20" cy="20" r="15" fill="none" stroke="var(--color-slate-200)" strokeWidth="6" strokeDasharray="3 2" />
        </svg>
        {emptyText}
      </div>
    );
  }

  const r = 52;
  const c = 2 * Math.PI * r;
  const lengths = shown.map((s) => (s.value / total) * c);
  const offsets = lengths.map((_, i) => lengths.slice(0, i).reduce((t, l) => t + l, 0));
  const pct = (v: number) => (total ? Math.round((v / total) * 1000) / 10 : 0);
  const focus = active !== null ? shown[active] : null;

  return (
    <div className={cn("flex flex-col items-center gap-4", layout === "side" && "sm:flex-row sm:items-center sm:gap-8")} data-donut>
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg viewBox="0 0 130 130" className="h-full w-full -rotate-90" role="img"
          aria-label={`${ariaLabel}: ${shown.map((s) => `${s.label} ${formatValue(s.value)} (${pct(s.value)}%)`).join(", ")}`}>
          <circle cx="65" cy="65" r={r} fill="none" stroke="var(--color-slate-100)" strokeWidth="18" />
          {shown.map((s, i) => {
            const gap = shown.length > 1 ? Math.min(2, lengths[i] / 2) : 0;
            return (
              <circle key={s.key} cx="65" cy="65" r={r} fill="none" stroke={s.color}
                strokeWidth={active === i ? 22 : 18}
                strokeDasharray={`${Math.max(lengths[i] - gap, 0.01)} ${c}`}
                strokeDashoffset={-offsets[i]}
                opacity={active === null || active === i ? 1 : 0.35}
                className="cursor-pointer transition-[opacity,stroke-width] duration-200"
                onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}>
                <title>{`${s.label}: ${formatValue(s.value)} (${pct(s.value)}%)`}</title>
              </circle>
            );
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-5 text-center">
          <span className="max-w-full truncate text-[11px] font-medium text-slate-500">{focus ? focus.label : centerLabel}</span>
          <span className="text-lg leading-tight font-semibold text-slate-900 tabular-nums">
            {focus ? formatValue(focus.value) : centerValue ?? formatValue(total)}
          </span>
          {focus && <span className="text-[11px] text-slate-500 tabular-nums">{pct(focus.value)}%</span>}
        </div>
      </div>
      <ul className="w-full min-w-0 space-y-0.5" aria-label={`${ariaLabel} legend`}>
        {shown.map((s, i) => (
          <li key={s.key}>
            <button type="button" onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(i)} onBlur={() => setActive(null)}
              className={cn("flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[13px] transition-colors",
                active === i ? "bg-slate-100" : "hover:bg-slate-50")}>
              <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: s.color }} aria-hidden />
              <span className="min-w-0 flex-1 truncate text-slate-700">{s.label}</span>
              <span className="font-medium text-slate-900 tabular-nums">{formatValue(s.value)}</span>
              <span className="w-11 text-right text-xs text-slate-500 tabular-nums">{pct(s.value)}%</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Keeps the first `max - 1` slices and folds the rest into "Other". */
export function foldSlices(slices: DonutSlice[], max = 8): DonutSlice[] {
  if (slices.length <= max) return slices;
  const kept = slices.slice(0, max - 1);
  const rest = slices.slice(max - 1).reduce((t, s) => t + s.value, 0);
  return [...kept, { key: "other", label: "Other", value: rest, color: "var(--color-slate-400)" }];
}
