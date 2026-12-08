"use client";

import { cn } from "@/components/ui/cn";
import type { Tone } from "@/lib/inventory";

export type SummaryTile = {
  key: string;
  label: string;
  value: string;
  hint?: string;
  tone?: Tone;
  /** Clicking filters the list below; `active` marks the current filter. */
  onClick?: () => void;
  active?: boolean;
};

const DOT: Record<Tone, string> = {
  neutral: "bg-slate-400", brand: "bg-brand-600", success: "bg-emerald-600", warning: "bg-amber-500", danger: "bg-red-600",
};

/** A row of compact summary figures above a list. Figures with an action
 * filter the list; the state is also given as text, never colour alone. */
export default function SummaryStrip({ tiles, loading }: { tiles: SummaryTile[]; loading?: boolean }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-summary>
      {tiles.map((tile) => {
        const body = (
          <>
            <span className="flex items-center gap-1.5 text-[12.5px] font-medium text-slate-500">
              <span className={cn("h-2 w-2 shrink-0 rounded-full", DOT[tile.tone ?? "neutral"])} aria-hidden />
              <span className="truncate">{tile.label}</span>
            </span>
            <span className="mt-2 block text-[22px] leading-none font-semibold tracking-tight text-slate-900 tabular-nums">
              {loading ? <span className="inline-block h-5 w-12 animate-pulse rounded bg-slate-100" /> : tile.value}
            </span>
            {tile.hint && <span className="mt-1 block truncate text-xs text-slate-500">{tile.hint}</span>}
          </>
        );
        const classes = cn("min-w-0 rounded-2xl border bg-white px-4 py-3.5 text-left shadow-card transition-colors",
          tile.active ? "border-brand-300 ring-2 ring-brand-100" : "border-slate-200/80");
        return tile.onClick ? (
          <button key={tile.key} type="button" onClick={tile.onClick} aria-pressed={tile.active}
            className={cn(classes, "hover:border-slate-300 focus-visible:ring-2 focus-visible:ring-brand-300 focus-visible:outline-none")}>
            {body}
          </button>
        ) : <div key={tile.key} className={classes}>{body}</div>;
      })}
    </div>
  );
}
