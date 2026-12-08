import type { ReactNode } from "react";

/** A read-only list of labelled settings. */
export default function InfoList({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-slate-100 border-t border-slate-100">
      {rows.map(([label, value]) => (
        <div key={label} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <dt className="text-sm text-slate-500">{label}</dt>
          <dd className="text-sm font-medium text-slate-900">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
