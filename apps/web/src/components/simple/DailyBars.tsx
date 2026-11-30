"use client";

import { useState } from "react";

import { CHROME, INK, SERIES } from "@/components/charts/tokens";
import { rupees } from "@/lib/simple";

export type DailyPoint = { date: string; used: number; wasted: number };

const VB_W = 720;
const VB_H = 220;
const PAD_L = 56;
const PAD_R = 10;
const PAD_T = 14;
const PAD_B = 28;

function niceMax(v: number): number {
  if (v <= 0) return 100;
  const mag = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * mag >= v / 1) ?? 10;
  return step * mag;
}

const shortMoney = (v: number) => (v >= 100000 ? `₹${(v / 100000).toFixed(1)}L` : v >= 1000 ? `₹${(v / 1000).toFixed(v >= 10000 ? 0 : 1)}k` : `₹${Math.round(v)}`);
const dayLabel = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/**
 * Daily food used and wasted as paired bars from one baseline. Each day is
 * one hit target spanning the full plot height; choosing it selects the
 * date. Keyboard: the day buttons are focusable and Enter/Space choose.
 */
export default function DailyBars({ points, selected, onSelect }: {
  points: DailyPoint[]; selected: string | null; onSelect: (date: string) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const max = niceMax(Math.max(...points.map((p) => Math.max(p.used, p.wasted)), 0));
  const plotW = VB_W - PAD_L - PAD_R;
  const plotH = VB_H - PAD_T - PAD_B;
  const slot = plotW / Math.max(points.length, 1);
  const barW = Math.max(2, Math.min(14, (slot - 4) / 2));
  const y = (v: number) => PAD_T + plotH - (v / max) * plotH;
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const labelEvery = Math.ceil(points.length / 8);
  const active = hover ?? (selected ? points.findIndex((p) => p.date === selected) : -1);
  const tip = active >= 0 ? points[active] : null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-4 text-xs text-slate-600">
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES.coffee }} />Food used</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES.dusk }} />Food wasted</span>
        <span className="ml-auto text-slate-500">Select a day to see its details</span>
      </div>
      <div className="relative">
        <svg viewBox={`0 0 ${VB_W} ${VB_H}`} className="h-auto w-full" role="img"
          aria-label={`Daily food used and wasted, ${points.length} days`} onPointerLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD_L} x2={VB_W - PAD_R} y1={y(t)} y2={y(t)} stroke={t === 0 ? CHROME.axis : CHROME.grid} strokeWidth={1} />
              <text x={PAD_L - 8} y={y(t) + 4} textAnchor="end" fontSize={11} fill={INK.muted}>{shortMoney(t)}</text>
            </g>
          ))}
          {points.map((p, i) => {
            const cx = PAD_L + slot * i + slot / 2;
            const isSel = p.date === selected;
            return (
              <g key={p.date}>
                {(isSel || hover === i) && (
                  <rect x={cx - slot / 2} y={PAD_T} width={slot} height={plotH} fill="var(--color-slate-100)" opacity={isSel ? 1 : 0.6} />
                )}
                {p.used > 0 && <Bar x={cx - barW - 1} w={barW} top={y(p.used)} bottom={y(0)} color={SERIES.coffee} />}
                {p.wasted > 0 && <Bar x={cx + 1} w={barW} top={y(p.wasted)} bottom={y(0)} color={SERIES.dusk} />}
                {i % labelEvery === 0 && (
                  <text x={cx} y={VB_H - 8} textAnchor="middle" fontSize={11} fill={isSel ? INK.primary : INK.muted}>{dayLabel(p.date)}</text>
                )}
                <rect x={cx - slot / 2} y={PAD_T} width={slot} height={plotH + PAD_B} fill="transparent" className="cursor-pointer"
                  tabIndex={0} role="button" aria-pressed={isSel}
                  aria-label={`${dayLabel(p.date)}: used ${rupees(p.used)}, wasted ${rupees(p.wasted)}`}
                  onPointerEnter={() => setHover(i)} onClick={() => onSelect(p.date)}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(p.date); } }} />
              </g>
            );
          })}
        </svg>
        {tip && (
          <div className="pointer-events-none absolute top-0 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-raised"
            style={{ left: `${Math.min(80, Math.max(0, ((PAD_L + slot * active + slot / 2) / VB_W) * 100 - 10))}%` }}>
            <p className="font-semibold text-slate-900">{dayLabel(tip.date)}</p>
            <p className="text-slate-600">Used <span className="font-medium text-slate-900 tabular-nums">{rupees(tip.used)}</span></p>
            <p className="text-slate-600">Wasted <span className="font-medium text-slate-900 tabular-nums">{rupees(tip.wasted)}</span></p>
          </div>
        )}
      </div>
    </div>
  );
}

/** A bar with a 4px rounded data end and a square base. */
function Bar({ x, w, top, bottom, color }: { x: number; w: number; top: number; bottom: number; color: string }) {
  const h = Math.max(1, bottom - top);
  const r = Math.min(4, w / 2, h);
  return (
    <path fill={color} d={`M${x},${bottom} V${top + r} Q${x},${top} ${x + r},${top} H${x + w - r} Q${x + w},${top} ${x + w},${top + r} V${bottom} Z`} />
  );
}
