"use client";

import { PERIODS, type PeriodKey, type PeriodValue } from "@/lib/simple";
import { TextInput } from "@/components/ui/Field";
import SegmentedControl from "@/components/ui/SegmentedControl";

/** This month / Last month / Last 7 days / Last 3 months / Custom range. */
export default function PeriodFilter({ value, onChange, options = PERIODS }: {
  value: PeriodValue; onChange: (v: PeriodValue) => void;
  /** The presets to offer; the dashboard adds Today and Last 30 days. */
  options?: { value: PeriodKey; label: string }[];
}) {
  return (
    <div className="flex min-w-0 max-w-full flex-wrap items-end gap-3">
      <SegmentedControl<PeriodKey> label="Period" value={value.period} options={options}
        onChange={(period) => onChange({ ...value, period })} />
      {value.period === "custom" && (
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="period-from">From</label>
          <div className="w-40 shrink-0"><TextInput id="period-from" type="date" value={value.date_from} max={value.date_to || undefined}
            onChange={(e) => onChange({ ...value, date_from: e.target.value })} /></div>
          <span className="text-sm text-slate-500">to</span>
          <label className="sr-only" htmlFor="period-to">To</label>
          <div className="w-40 shrink-0"><TextInput id="period-to" type="date" value={value.date_to} min={value.date_from || undefined}
            onChange={(e) => onChange({ ...value, date_to: e.target.value })} /></div>
        </div>
      )}
    </div>
  );
}
