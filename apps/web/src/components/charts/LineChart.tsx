"use client";

import { useState } from "react";

import { niceMax } from "@/lib/dashboardAnalytics";
import type { ColumnDatum, ColumnSeries } from "./ColumnChart";
import { AREA_OPACITY, CHROME, INK, LINE_WIDTH, MARKER_RADIUS, RING_WIDTH } from "./tokens";

const WIDE = 720;
const H = 230;
const PAD_L = 58;
const PAD_R = 12;
const PAD_T = 12;
const PAD_B = 28;

/**
 * A time series as one or two lines on one y-axis (never a second axis),
 * with a light wash under the first series. Hovering or focusing anywhere
 * in the plot shows a crosshair and every series' value for that period.
 * A legend is shown for two series; a single series is named by its card.
 */
export default function LineChart({ data, series, formatValue, formatTick, ariaLabel, compact = false }: {
  data: ColumnDatum[]; series: ColumnSeries[]; formatValue: (v: number) => string; formatTick?: (v: number) => string;
  ariaLabel: string; compact?: boolean;
}) {
  const W = compact ? 380 : WIDE;
  const [active, setActive] = useState<number | null>(null);
  const max = niceMax(Math.max(0, ...data.flatMap((d) => d.values.map((v) => v ?? 0))));
  const plotW = W - PAD_L - PAD_R;
  const plotH = H - PAD_T - PAD_B;
  const step = data.length > 1 ? plotW / (data.length - 1) : 0;
  const x = (i: number) => PAD_L + (data.length > 1 ? step * i : plotW / 2);
  const y = (v: number) => PAD_T + plotH - (v / max) * plotH;
  const every = Math.ceil(data.length / (compact ? 5 : 9));
  const tick = formatTick ?? formatValue;
  const tip = active !== null ? data[active] : null;
  const path = (j: number) => data.map((d, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(d.values[j] ?? 0)}`).join(" ");

  function pick(clientX: number, rect: DOMRect) {
    const px = ((clientX - rect.left) / rect.width) * W;
    const i = data.length > 1 ? Math.round((px - PAD_L) / step) : 0;
    setActive(Math.max(0, Math.min(data.length - 1, i)));
  }

  return (
    <div className="space-y-2">
      {series.length > 1 && (
        <div className="flex flex-wrap gap-4 text-xs text-slate-600" aria-hidden>
          {series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-4 rounded-full" style={{ background: s.color }} />{s.label}
            </span>
          ))}
        </div>
      )}
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full touch-none" role="img" aria-label={ariaLabel}
          tabIndex={0} onPointerMove={(e) => pick(e.clientX, e.currentTarget.getBoundingClientRect())}
          onPointerLeave={() => setActive(null)} onBlur={() => setActive(null)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") setActive((a) => Math.min(data.length - 1, (a ?? -1) + 1));
            if (e.key === "ArrowLeft") setActive((a) => Math.max(0, (a ?? data.length) - 1));
          }}>
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={PAD_L} x2={W - PAD_R} y1={y(f * max)} y2={y(f * max)} stroke={f === 0 ? CHROME.axis : CHROME.grid} />
              <text x={PAD_L - 8} y={y(f * max) + 4} textAnchor="end" fontSize={11} fill={INK.muted}>{tick(f * max)}</text>
            </g>
          ))}
          {data.length > 1 && series[0] && (
            <path d={`${path(0)} L${x(data.length - 1)},${y(0)} L${x(0)},${y(0)} Z`} fill={series[0].color} opacity={AREA_OPACITY} />
          )}
          {series.map((s, j) => (
            <path key={s.key} d={path(j)} fill="none" stroke={s.color} strokeWidth={LINE_WIDTH} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {data.map((d, i) => i % every === 0 && (
            <text key={d.key} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill={INK.muted}>{d.label}</text>
          ))}
          {active !== null && (
            <g>
              <line x1={x(active)} x2={x(active)} y1={PAD_T} y2={PAD_T + plotH} stroke={CHROME.axis} strokeDasharray="3 3" />
              {series.map((s, j) => (
                <circle key={s.key} cx={x(active)} cy={y(data[active].values[j] ?? 0)} r={MARKER_RADIUS} fill={s.color}
                  stroke={CHROME.surface} strokeWidth={RING_WIDTH} />
              ))}
            </g>
          )}
        </svg>
        {tip && active !== null && (
          <div className="pointer-events-none absolute top-0 z-10 min-w-36 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-raised"
            style={{ left: `${Math.min(76, Math.max(0, (x(active) / W) * 100 - 10))}%` }} role="status">
            <p className="font-semibold text-slate-900">{tip.title ?? tip.label}</p>
            {series.map((s, j) => (
              <p key={s.key} className="flex items-center justify-between gap-3 text-slate-600">
                <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: s.color }} />{s.label}</span>
                <span className="font-medium text-slate-900 tabular-nums">{tip.values[j] === null ? "—" : formatValue(tip.values[j] ?? 0)}</span>
              </p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
