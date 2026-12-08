"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { niceMax } from "@/lib/dashboardAnalytics";
import { CHROME, INK } from "./tokens";

export type ColumnSeries = { key: string; label: string; color: string };
export type ColumnDatum = { key: string; label: string; title?: string; values: (number | null)[]; href?: string };

const WIDE = 720;
const H = 230;
const PAD_L = 54;
const PAD_R = 8;
const PAD_T = 12;
const PAD_B = 28;

/**
 * Vertical columns from one baseline, one or two series per group (fixed
 * series order and colours, never cycled). Each group is a hit target the
 * full plot height: hover or focus shows the values; with `href`, a click
 * or Enter opens the drill-down. A legend is shown for two series.
 */
export default function ColumnChart({ data, series, formatValue, formatTick, ariaLabel, compact = false, stacked = false }: {
  data: ColumnDatum[]; series: ColumnSeries[]; formatValue: (v: number) => string; formatTick?: (v: number) => string;
  ariaLabel: string;
  /** For narrow cards: a narrower drawing, so labels stay readable when scaled. */
  compact?: boolean;
  /** Stack the series in one column per group (parts of a whole), with a
   * 2px surface gap between segments; the tooltip still lists each part. */
  stacked?: boolean;
}) {
  const W = compact ? 380 : WIDE;
  const router = useRouter();
  const [active, setActive] = useState<number | null>(null);
  const max = niceMax(Math.max(0, ...(stacked
    ? data.map((d) => d.values.reduce<number>((t, v) => t + Math.max(0, v ?? 0), 0))
    : data.flatMap((d) => d.values.map((v) => v ?? 0)))));
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;
  const slot = plotW / Math.max(data.length, 1);
  const n = series.length;
  const cols = stacked ? 1 : n;
  const barW = Math.max(3, Math.min(stacked ? 28 : 22, (slot - 6) / cols - 2));
  const y = (v: number) => PAD_T + plotH - (v / max) * plotH;
  const every = Math.ceil(data.length / (compact ? 5 : 9));
  const tick = formatTick ?? formatValue;
  const tip = active !== null ? data[active] : null;

  return (
    <div className="space-y-2">
      {n > 1 && (
        <div className="flex flex-wrap gap-4 text-xs text-slate-600" aria-hidden>
          {series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />{s.label}
            </span>
          ))}
        </div>
      )}
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={ariaLabel} onPointerLeave={() => setActive(null)}>
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={PAD_L} x2={W - PAD_R} y1={y(f * max)} y2={y(f * max)} stroke={f === 0 ? CHROME.axis : CHROME.grid} />
              <text x={PAD_L - 8} y={y(f * max) + 4} textAnchor="end" fontSize={11} fill={INK.muted}>{tick(f * max)}</text>
            </g>
          ))}
          {data.map((d, i) => {
            const cx = PAD_L + slot * i + slot / 2;
            const left = cx - (cols * (barW + 2)) / 2;
            let base = 0;
            const topIndex = stacked ? d.values.reduce<number>((last, v, j) => ((v ?? 0) > 0 ? j : last), -1) : -1;
            return (
              <g key={d.key}>
                {active === i && <rect x={cx - slot / 2} y={PAD_T} width={slot} height={plotH} fill="var(--color-slate-100)" />}
                {stacked && d.values.map((v, j) => {
                  if (!v || v <= 0) return null;
                  const bottom = y(base);
                  base += v;
                  // The 2px surface gap sits above every segment but the top one.
                  const top = Math.min(bottom - 1, y(base) + (j === topIndex ? 0 : 2));
                  const x = left;
                  const r = j === topIndex ? Math.min(4, barW / 2, bottom - top) : 0;
                  return <path key={j} fill={series[j].color}
                    d={`M${x},${bottom} V${top + r} Q${x},${top} ${x + r},${top} H${x + barW - r} Q${x + barW},${top} ${x + barW},${top + r} V${bottom} Z`} />;
                })}
                {!stacked && d.values.map((v, j) => {
                  if (!v || v <= 0) return null;
                  const top = y(v);
                  const h = Math.max(1, y(0) - top);
                  const x = left + j * (barW + 2);
                  const r = Math.min(4, barW / 2, h);
                  return <path key={j} fill={series[j].color}
                    d={`M${x},${y(0)} V${top + r} Q${x},${top} ${x + r},${top} H${x + barW - r} Q${x + barW},${top} ${x + barW},${top + r} V${y(0)} Z`} />;
                })}
                {i % every === 0 && <text x={cx} y={H - 8} textAnchor="middle" fontSize={11} fill={INK.muted}>{d.label}</text>}
                <rect x={cx - slot / 2} y={PAD_T} width={slot} height={plotH + PAD_B} fill="transparent"
                  className={d.href ? "cursor-pointer" : undefined} tabIndex={0}
                  role={d.href ? "link" : "img"}
                  aria-label={`${d.title ?? d.label}: ${series.map((s, j) => `${s.label} ${d.values[j] === null ? "not recorded" : formatValue(d.values[j] ?? 0)}`).join(", ")}`}
                  onPointerEnter={() => setActive(i)} onFocus={() => setActive(i)} onBlur={() => setActive(null)}
                  onClick={() => d.href && router.push(d.href)}
                  onKeyDown={(e) => { if (d.href && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); router.push(d.href); } }} />
              </g>
            );
          })}
        </svg>
        {tip && active !== null && (
          <div className="pointer-events-none absolute top-0 z-10 min-w-36 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-raised"
            style={{ left: `${Math.min(78, Math.max(0, ((PAD_L + slot * active + slot / 2) / W) * 100 - 9))}%` }}>
            <p className="font-semibold text-slate-900">{tip.title ?? tip.label}</p>
            {series.map((s, j) => (
              <p key={s.key} className="flex items-center justify-between gap-3 text-slate-600">
                <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm" style={{ background: s.color }} />{s.label}</span>
                <span className="font-medium text-slate-900 tabular-nums">{tip.values[j] === null ? "—" : formatValue(tip.values[j] ?? 0)}</span>
              </p>
            ))}
            {tip.href && <p className="mt-1 text-[11px] text-brand-700">Click to open</p>}
          </div>
        )}
      </div>
    </div>
  );
}
