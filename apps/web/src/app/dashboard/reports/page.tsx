"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowDown, ArrowRight, ArrowUp, ArrowUpDown, BarChart3, Bell, Boxes, ChefHat, ExternalLink, FileDown, FileSpreadsheet,
  ListTodo, Printer, ShoppingCart, Trash2, Users, Wallet, type LucideIcon,
} from "lucide-react";

import { api, apiDownload } from "@/lib/api/client";
import { REPORT_CATALOG_ENDPOINT, REPORT_LOOKUPS_ENDPOINT, reportEndpoint, reportExportEndpoint } from "@/lib/api/endpoints";
import type { CatalogEntry, CompareMode, ReportColumn, ReportData } from "@/lib/analytics";
import { periodError, presetPeriod } from "@/lib/outsourcedMath";
import { errorMessage, formatDay, formatRupees } from "@/lib/payments";
import { REPORT_GROUPS, sortRows, type SortState } from "@/lib/reportsWorkspace";
import { plainQuantity } from "@/lib/stockMath";
import Button from "@/components/ui/Button";
import { Field, SelectInput, TextInput } from "@/components/ui/Field";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SearchInput from "@/components/ui/SearchInput";
import SearchSelect from "@/components/ui/SearchSelect";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, Spinner, TableSkeleton } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";

type Lists = { categories: { id: number; name: string }[]; items: { id: number; name: string; category_id?: number }[];
  suppliers: { id: number; name: string }[]; sessions: { id: number; name: string }[] };
type Preset = "today" | "week" | "month" | "last_month" | "custom";
type Row = Record<string, string | number | null>;

const PAGE = 25;
const NUMERIC = ["money", "qty", "number", "percent"];
const GROUP_ICONS: Record<string, LucideIcon> = {
  Inventory: Boxes, Purchases: ShoppingCart, Consumption: ChefHat, "Food waste": Trash2, Headcount: Users,
  "Bills & payments": Wallet, Tasks: ListTodo, "Alerts & hygiene": Bell,
};

function iso(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function periodFor(preset: Exclude<Preset, "custom">): { from: string; to: string } {
  const today = new Date();
  if (preset === "last_month") {
    return { from: iso(new Date(today.getFullYear(), today.getMonth() - 1, 1)), to: iso(new Date(today.getFullYear(), today.getMonth(), 0)) };
  }
  return presetPeriod(preset, today);
}

function cell(column: ReportColumn, row: Row) {
  const value = row[column.key];
  if (value === null || value === undefined || value === "") return <span className="text-slate-400">—</span>;
  if (column.kind === "money") return formatRupees(value);
  if (column.kind === "percent") return `${value}%`;
  if (column.kind === "date") return formatDay(String(value));
  if (column.kind === "qty") return `${plainQuantity(String(value))} ${column.unit_key ? row[column.unit_key] ?? "" : ""}`.trim();
  return String(value);
}

function totalText(t: ReportData["totals"][number]) {
  if (t.value === null) return t.kind === "percent" ? "Not comparable" : "—";
  if (t.kind === "money") return formatRupees(t.value);
  if (t.kind === "percent") return `${t.value}%`;
  if (t.kind === "qty") return `${plainQuantity(t.value)} ${t.unit ?? ""}`.trim();
  return t.value;
}

/**
 * The reports workspace (redesigned 7 Dec 2026, owner request): category
 * tabs, the reports of the category, filters, summary figures and a sortable,
 * paged table with drill-down to the records. Tables, not graphs. Every
 * figure comes from the report API, which checks each report's permission
 * and keeps to the signed-in user's campus; Excel and PDF are the API's own.
 */
export default function ReportsPage() {
  const toast = useToast();
  const [catalog, setCatalog] = useState<CatalogEntry[] | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [group, setGroup] = useState("");
  const [selected, setSelected] = useState("");
  const [preset, setPreset] = useState<Preset>("month");
  const [period, setPeriod] = useState(() => periodFor("month"));
  const [filters, setFilters] = useState({ supplier: "", category: "", item: "", session: "" });
  const [compare, setCompare] = useState<CompareMode>("elapsed");
  const [lists, setLists] = useState<Lists>({ categories: [], items: [], suppliers: [], sessions: [] });
  const [report, setReport] = useState<ReportData | null>(null);
  const [error, setError] = useState("");
  const [loadedUrl, setLoadedUrl] = useState("");
  const [exporting, setExporting] = useState<"xlsx" | "pdf" | null>(null);
  const [sort, setSort] = useState<SortState>(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    api.get<{ items: CatalogEntry[] }>(REPORT_CATALOG_ENDPOINT)
      .then((r) => {
        setCatalog(r.items);
        const firstGroup = REPORT_GROUPS.find((g) => r.items.some((i) => i.group === g)) ?? r.items[0]?.group ?? "";
        setGroup(firstGroup);
        const first = r.items.find((i) => i.group === firstGroup && !i.href);
        if (first) setSelected(first.key);
      })
      .catch((err: unknown) => setCatalogError(errorMessage(err, "Unable to load the reports.")));
    api.get<Omit<Lists, "sessions"> & { meal_sessions: Lists["sessions"] }>(REPORT_LOOKUPS_ENDPOINT)
      .then((o) => setLists({ categories: o.categories, items: o.items, suppliers: o.suppliers, sessions: o.meal_sessions }))
      .catch(() => undefined);
  }, []);

  const groups = useMemo(() => {
    const out: { name: string; entries: CatalogEntry[] }[] = [];
    const names = [...REPORT_GROUPS, ...new Set((catalog ?? []).map((c) => c.group))].filter((g, i, all) => all.indexOf(g) === i);
    for (const name of names) {
      const entries = (catalog ?? []).filter((c) => c.group === name);
      if (entries.length) out.push({ name, entries });
    }
    return out;
  }, [catalog]);

  const entry = catalog?.find((c) => c.key === selected) ?? null;
  const wants = (f: string) => Boolean(entry?.filters.includes(f as never));
  const invalid = wants("period") ? periodError(period.from, period.to) : undefined;
  const query = new URLSearchParams();
  if (entry && !entry.href) {
    if (entry.filters.includes("period")) { query.set("date_from", period.from); query.set("date_to", period.to); }
    if (entry.filters.includes("supplier") && filters.supplier) query.set("supplier_id", filters.supplier);
    if (entry.filters.includes("category") && filters.category) query.set("category_id", filters.category);
    if (entry.filters.includes("item") && filters.item) query.set("item_id", filters.item);
    if (entry.filters.includes("meal_session") && filters.session) query.set("meal_session_id", filters.session);
    if (entry.filters.includes("compare")) query.set("compare", compare);
  }
  const requestUrl = entry && !entry.href && !invalid ? `${reportEndpoint(entry.key)}?${query}` : "";
  const loading = Boolean(requestUrl) && loadedUrl !== requestUrl;

  useEffect(() => {
    if (!requestUrl) return;
    let active = true;
    api.get<ReportData>(requestUrl)
      .then((r) => { if (active) { setReport(r); setError(""); setPage(1); } })
      .catch((err: unknown) => { if (active) { setReport(null); setError(errorMessage(err, "Unable to load the report.")); } })
      .finally(() => active && setLoadedUrl(requestUrl));
    return () => { active = false; };
  }, [requestUrl]);

  function choose(key: string) {
    if (key === selected) return;
    setSelected(key); setReport(null); setSort(null); setSearch(""); setPage(1);
  }

  function chooseGroup(name: string) {
    setGroup(name);
    const first = catalog?.find((c) => c.group === name && !c.href);
    if (first) choose(first.key);
  }

  function exportReport(format: "xlsx" | "pdf") {
    if (!entry || !report) return;
    setExporting(format);
    const body: Record<string, unknown> = { format, compare };
    query.forEach((value, key) => { body[key] = key.endsWith("_id") ? Number(value) : value; });
    apiDownload(reportExportEndpoint(entry.key), body)
      .then(({ blob, filename }) => {
        const name = filename ?? `${entry.key}.${format}`;
        const href = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = href; link.download = name; document.body.appendChild(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(href), 1000);
        toast.success(`${format === "xlsx" ? "Excel" : "PDF"} file downloaded: ${name}`);
      })
      .catch((err: unknown) => toast.error(errorMessage(err, "The export could not be created.")))
      .finally(() => setExporting(null));
  }

  const items = lists.items.filter((i) => !filters.category || String(i.category_id) === filters.category);
  const canExport = Boolean(report && !loading && !error && report.key === selected);
  const current = groups.find((g) => g.name === group);

  return (
    <div className="space-y-5 pb-8" data-reports-workspace>
      <style>{"@media print { @page { size: A4 landscape; margin: 12mm; } }"}</style>
      <PageHeader eyebrow="Reports" icon={BarChart3} title="Reports"
        description="Choose a category and a report, set the period and filters, then read, sort or export the result. Every figure comes from your campus's records."
        actions={entry && !entry.href ? (
          <div className="flex flex-wrap gap-2 print:hidden">
            <Button variant="secondary" icon={<FileSpreadsheet size={15} aria-hidden />} loading={exporting === "xlsx"} disabled={!canExport || exporting !== null} onClick={() => exportReport("xlsx")}>Excel</Button>
            <Button variant="secondary" icon={<FileDown size={15} aria-hidden />} loading={exporting === "pdf"} disabled={!canExport || exporting !== null} onClick={() => exportReport("pdf")}>PDF</Button>
            <Button variant="ghost" icon={<Printer size={15} aria-hidden />} disabled={!canExport} onClick={() => window.print()}>Print</Button>
          </div>
        ) : undefined} />

      {catalogError ? <div className="rounded-2xl border border-slate-200/80 bg-white"><ErrorState title="Couldn't load the reports" message={catalogError} /></div>
        : !catalog ? <div className="rounded-2xl border border-slate-200/80 bg-white p-6"><Spinner label="Loading reports" /></div>
        : catalog.length === 0 ? (
          <div className="rounded-2xl border border-slate-200/80 bg-white">
            <EmptyState icon={BarChart3} title="No reports available" description="Reports appear for the modules your account can read. Ask your Admin for report access." />
          </div>
        ) : (
          <>
            {/* Category tabs */}
            <nav aria-label="Report categories" className="print:hidden">
              <ul className="flex flex-wrap gap-2" role="tablist">
                {groups.map((g) => {
                  const Icon = GROUP_ICONS[g.name] ?? BarChart3;
                  const active = g.name === group;
                  return (
                    <li key={g.name}>
                      <button type="button" role="tab" aria-selected={active} onClick={() => chooseGroup(g.name)} data-report-group={g.name}
                        className={cn("flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-[13px] font-medium transition-colors",
                          active ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900")}>
                        <Icon size={14} aria-hidden className={active ? "text-brand-200" : "text-slate-400"} />
                        {g.name}
                        <span className={cn("rounded-full px-1.5 text-[11px] tabular-nums", active ? "bg-white/15 text-white" : "bg-slate-100 text-slate-500")}>{g.entries.length}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </nav>

            <div className="grid gap-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
              {/* Reports in the category */}
              <aside className="space-y-2 print:hidden" aria-label={`${group} reports`}>
                {current?.entries.map((c) => c.href ? (
                  <Link key={c.key} href={c.href} className="group block rounded-xl border border-slate-200/80 bg-white px-4 py-3 transition-colors hover:border-slate-300">
                    <span className="flex items-center justify-between gap-2 text-[13px] font-semibold text-slate-800">{c.title}
                      <ArrowRight size={14} aria-hidden className="text-slate-400 group-hover:text-slate-700" /></span>
                    <span className="mt-0.5 line-clamp-2 block text-xs text-slate-500">{c.description}</span>
                    <span className="mt-1 block text-[11px] font-medium text-brand-700">Opens its own page</span>
                  </Link>
                ) : (
                  <button key={c.key} type="button" onClick={() => choose(c.key)} aria-pressed={selected === c.key} data-report-option={c.key}
                    className={cn("block w-full rounded-xl border px-4 py-3 text-left transition-colors",
                      selected === c.key ? "border-brand-300 bg-brand-50/60 ring-1 ring-brand-200" : "border-slate-200/80 bg-white hover:border-slate-300")}>
                    <span className="block text-[13px] font-semibold text-slate-800">{c.title}</span>
                    <span className="mt-0.5 line-clamp-2 block text-xs text-slate-500">{c.description}</span>
                  </button>
                ))}
              </aside>

              <div className="min-w-0 space-y-4">
                {!entry ? (
                  <div className="rounded-2xl border border-slate-200/80 bg-white">
                    <EmptyState icon={BarChart3} title="Choose a report" description="Pick a report from the list to see it here." />
                  </div>
                ) : (
                  <>
                    {/* Filters */}
                    <section className="rounded-2xl border border-slate-200/80 bg-white p-4 print:hidden" aria-label="Report filters">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <h2 className="text-[15px] font-semibold text-slate-900">{entry.title}</h2>
                          <p className="mt-0.5 text-xs text-slate-500">{entry.description}</p>
                        </div>
                        {report?.campus.name && <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">Campus: {report.campus.name}</span>}
                      </div>
                      {wants("period") && (
                        <div className="mt-4 overflow-x-auto">
                          <SegmentedControl<Preset> label="Period" value={preset}
                            onChange={(v) => { setPreset(v); if (v !== "custom") setPeriod(periodFor(v)); }}
                            options={[{ value: "today", label: "Today" }, { value: "week", label: "This week" }, { value: "month", label: "This month" },
                              { value: "last_month", label: "Last month" }, { value: "custom", label: "Custom" }]} />
                        </div>
                      )}
                      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4 xl:items-end">
                        {wants("period") && (
                          <>
                            <Field label="From">
                              {({ id }) => <TextInput id={id} type="date" value={period.from} max={period.to || undefined}
                                onChange={(e) => { setPreset("custom"); setPeriod((p) => ({ ...p, from: e.target.value })); }} />}
                            </Field>
                            <Field label="To" error={invalid && period.from && period.to ? invalid : undefined}>
                              {({ id }) => <TextInput id={id} type="date" value={period.to} min={period.from || undefined}
                                onChange={(e) => { setPreset("custom"); setPeriod((p) => ({ ...p, to: e.target.value })); }} />}
                            </Field>
                          </>
                        )}
                        {wants("compare") && (
                          <Field label="Compare with">
                            {({ id }) => (
                              <SelectInput id={id} value={compare} onChange={(e) => setCompare(e.target.value as CompareMode)}>
                                <option value="elapsed">Same days, previous month</option><option value="full">Full months</option><option value="previous">Previous equal period</option>
                              </SelectInput>
                            )}
                          </Field>
                        )}
                        {wants("supplier") && (
                          <Field label="Supplier">
                            {({ id }) => <SearchSelect id={id} value={filters.supplier} noun="suppliers" emptyLabel="All suppliers"
                              options={lists.suppliers.map((s) => ({ value: String(s.id), label: s.name }))} onChange={(v) => setFilters((f) => ({ ...f, supplier: v }))} />}
                          </Field>
                        )}
                        {wants("category") && (
                          <Field label="Category">
                            {({ id }) => <SearchSelect id={id} value={filters.category} noun="categories" emptyLabel="All categories"
                              options={lists.categories.map((c) => ({ value: String(c.id), label: c.name }))} onChange={(v) => setFilters((f) => ({ ...f, category: v, item: "" }))} />}
                          </Field>
                        )}
                        {wants("item") && (
                          <Field label="Item">
                            {({ id }) => <SearchSelect id={id} value={filters.item} noun="items" emptyLabel="All items"
                              options={items.map((i) => ({ value: String(i.id), label: i.name }))} onChange={(v) => setFilters((f) => ({ ...f, item: v }))} />}
                          </Field>
                        )}
                        {wants("meal_session") && (
                          <Field label="Meal session">
                            {({ id }) => (
                              <SelectInput id={id} value={filters.session} onChange={(e) => setFilters((f) => ({ ...f, session: e.target.value }))}>
                                <option value="">All meal sessions</option>
                                {lists.sessions.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                              </SelectInput>
                            )}
                          </Field>
                        )}
                      </div>
                    </section>

                    {entry.href ? (
                      <Link href={entry.href} className="inline-flex items-center gap-2 text-sm font-medium text-brand-700 hover:underline" data-report-link>
                        Open {entry.title} <ArrowRight size={14} aria-hidden />
                      </Link>
                    ) : invalid ? (
                      <div className="rounded-2xl border border-slate-200/80 bg-white"><EmptyState icon={BarChart3} title="Check the period" description={invalid} /></div>
                    ) : error ? (
                      <div className="rounded-2xl border border-slate-200/80 bg-white"><ErrorState title="Couldn't load the report" message={error} /></div>
                    ) : !report ? (
                      <div className="rounded-2xl border border-slate-200/80 bg-white p-4"><TableSkeleton rows={6} columns={6} /></div>
                    ) : (
                      <ReportResult report={report} loading={loading} sort={sort} setSort={setSort} search={search}
                        setSearch={(v) => { setSearch(v); setPage(1); }} page={page} setPage={setPage} />
                    )}
                  </>
                )}
              </div>
            </div>
          </>
        )}
    </div>
  );
}

function ReportResult({ report, loading, sort, setSort, search, setSearch, page, setPage }: {
  report: ReportData; loading: boolean; sort: SortState; setSort: (s: SortState) => void; search: string;
  setSearch: (v: string) => void; page: number; setPage: (p: number) => void;
}) {
  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    const rows = term ? report.rows.filter((r) => report.columns.some((c) => String(r[c.key] ?? "").toLowerCase().includes(term)))
      : report.rows;
    return sortRows(rows, sort, report.columns);
  }, [report, search, sort]);
  const pages = Math.max(1, Math.ceil(visible.length / PAGE));
  const shown = visible.slice((Math.min(page, pages) - 1) * PAGE, Math.min(page, pages) * PAGE);
  const hasLinks = report.rows.some((r) => typeof r._link === "string");
  const [headline, ...rest] = report.totals;
  const tiles = headline ? [headline, ...rest.slice(0, 3)] : [];
  const more = rest.slice(3);

  return (
    <div className={cn("space-y-4 transition-opacity", loading && "opacity-60")} data-report={report.key} aria-busy={loading}>
      {tiles.length > 0 && (
        <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4" data-report-totals>
          {tiles.map((t) => (
            <div key={t.label} className="rounded-2xl border border-slate-200/80 bg-white px-4 py-3">
              <dt className="truncate text-xs text-slate-500">{t.label}</dt>
              <dd className="mt-1 truncate text-lg font-semibold text-slate-900 tabular-nums">{totalText(t)}</dd>
            </div>
          ))}
        </dl>
      )}

      <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white">
        <div className="flex flex-col gap-3 border-b border-slate-100 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs text-slate-500">
            {report.period ? `${formatDay(report.period.date_from)} – ${formatDay(report.period.date_to)}` : `As of ${formatDay(report.as_of)}`}
            {report.comparison ? ` · compared with ${formatDay(report.comparison.previous.date_from)} – ${formatDay(report.comparison.previous.date_to)}` : ""}
            {report.filters.map((f) => ` · ${f.label}: ${f.value}`).join("")}
            {` · ${report.row_count.toLocaleString("en-IN")} row${report.row_count === 1 ? "" : "s"}`}
          </p>
          {report.rows.length > 0 && <SearchInput label="Search this report" value={search} onChange={setSearch} placeholder="Search rows" className="w-full sm:w-60 print:hidden" />}
        </div>
        {report.rows.length === 0 ? (
          <EmptyState compact className="m-4" icon={BarChart3} title="No records for these filters" description="Widen the period or clear a filter." />
        ) : visible.length === 0 ? (
          <EmptyState compact className="m-4" icon={BarChart3} title="No rows match" description="Change or clear the search." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]" style={{ minWidth: `${Math.max(640, report.columns.length * 130)}px` }}>
              <thead className="bg-slate-50/80 text-xs text-slate-500">
                <tr>
                  {report.columns.map((c) => {
                    const active = sort?.key === c.key;
                    const Icon = !active ? ArrowUpDown : sort.dir === "asc" ? ArrowUp : ArrowDown;
                    return (
                      <th key={c.key} scope="col" aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
                        className={cn("px-4 py-2.5 font-medium", NUMERIC.includes(c.kind) && "text-right")}>
                        <button type="button" className={cn("inline-flex items-center gap-1 hover:text-slate-800", active && "text-slate-800")}
                          onClick={() => setSort(!active ? { key: c.key, dir: "asc" } : sort.dir === "asc" ? { key: c.key, dir: "desc" } : null)}>
                          {c.label}<Icon size={12} aria-hidden className={active ? "" : "opacity-40"} />
                        </button>
                      </th>
                    );
                  })}
                  {hasLinks && <th scope="col" className="w-10 px-2 print:hidden"><span className="sr-only">Open</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shown.map((row, i) => (
                  <tr key={i} className="text-slate-700 hover:bg-slate-50/70">
                    {report.columns.map((c) => (
                      <td key={c.key} className={cn("px-4 py-2.5", NUMERIC.includes(c.kind) && "text-right whitespace-nowrap tabular-nums")}>{cell(c, row)}</td>
                    ))}
                    {hasLinks && (
                      <td className="px-2 text-right print:hidden">
                        {typeof row._link === "string" && (
                          <Link href={row._link} aria-label="Open the record" className="inline-flex rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700">
                            <ExternalLink size={14} aria-hidden />
                          </Link>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {visible.length > PAGE && (
          <div className="border-t border-slate-100 p-3 print:hidden">
            <Pagination page={Math.min(page, pages)} pageCount={pages} total={visible.length} pageSize={PAGE} onPageChange={setPage} noun="rows" />
          </div>
        )}
        {more.length > 0 && (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-2 border-t border-slate-100 px-4 py-3 text-[13px] sm:grid-cols-2 lg:grid-cols-3">
            {more.map((t) => (
              <div key={t.label} className="flex justify-between gap-3"><dt className="text-slate-600">{t.label}</dt><dd className="font-semibold tabular-nums">{totalText(t)}</dd></div>
            ))}
          </dl>
        )}
        {report.notes.length > 0 && (
          <ul className="list-disc space-y-1 border-t border-slate-100 px-4 py-3 pl-8 text-xs text-slate-500">{report.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        )}
      </section>
    </div>
  );
}
