"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CalendarDays, FilePlus2, FileText, SlidersHorizontal, X } from "lucide-react";

import { api } from "@/lib/api/client";
import { ENDPOINTS, POSSIBLE_DUPLICATES_ENDPOINT } from "@/lib/api/endpoints";
import {
  canEnterBills,
  canRecordPayments,
  canReviewDuplicates,
  errorMessage,
  fetchAllPages,
  formatDay,
  formatRupees,
  toAmount,
  type BillBalance,
  type Page,
  type PossibleDuplicate,
  type SupplierBalance,
} from "@/lib/payments";
import Badge from "@/components/ui/Badge";
import { useAuthorization } from "@/components/layout/AuthorizationContext";
import BillDetailModal from "@/components/payments/BillDetailModal";
import PaymentStatusBadge from "@/components/payments/PaymentStatusBadge";
import SummaryStrip from "@/components/inventory/SummaryStrip";
import RecordPaymentModal from "@/components/payments/RecordPaymentModal";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, SelectInput, TextInput } from "@/components/ui/Field";
import SearchSelect from "@/components/ui/SearchSelect";
import PageHeader from "@/components/ui/PageHeader";
import Pagination from "@/components/ui/Pagination";
import SegmentedControl from "@/components/ui/SegmentedControl";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/States";
import { TBody, TD, TH, THead, TR, Table } from "@/components/ui/Table";

type Filters = {
  supplierId: string;
  scope: "all" | "open" | "duplicates";
  dateFrom: string;
  dateTo: string;
  search: string;
  /** Payment status, incl. OVERDUE ("" = any). */
  payment: string;
  /** "yes" = against a purchase order, "no" = without one. */
  linked: string;
  sort: string;
};

const NO_FILTERS: Filters = {
  supplierId: "",
  scope: "all",
  dateFrom: "",
  dateTo: "",
  search: "",
  payment: "",
  linked: "",
  sort: "date:desc",
};

type BillSummary = {
  total_bills: number;
  total_billed: string;
  amount_paid: string;
  outstanding: string;
  overdue_bills: number;
  overdue_amount: string;
  partially_paid_bills: number;
  awaiting_verification: number;
  recorded_this_month: number;
};

const SORTS = [
  { value: "date:desc", label: "Newest bill first" },
  { value: "date:asc", label: "Oldest bill first" },
  { value: "due:asc", label: "Due soonest" },
  { value: "outstanding:desc", label: "Most outstanding" },
  { value: "total:desc", label: "Largest total" },
  { value: "invoice:asc", label: "Invoice number" },
];

const PAGE_SIZES = [20, 50, 100];

function listUrl(filters: Filters, search: string, page: number, pageSize: number) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (filters.supplierId) params.set("supplier_id", filters.supplierId);
  if (filters.scope === "open") params.set("open_only", "true");
  if (filters.dateFrom) params.set("date_from", filters.dateFrom);
  if (filters.dateTo) params.set("date_to", filters.dateTo);
  if (search) params.set("search", search);
  if (filters.payment) params.set("payment", filters.payment);
  if (filters.linked) params.set("linked", filters.linked === "yes" ? "true" : "false");
  const [sort, direction] = filters.sort.split(":");
  if (filters.sort !== NO_FILTERS.sort) {
    params.set("sort", sort);
    params.set("direction", direction);
  }
  return `${ENDPOINTS.supplierBillBalances}?${params}`;
}

const linkButton =
  "inline-flex h-10 items-center gap-2 rounded-lg bg-brand-600 px-4 text-sm font-medium text-white shadow-sm transition-colors hover:bg-brand-700";

export default function SupplierBillsPanel() {
  const { role, permissions } = useAuthorization();
  const canEnter = canEnterBills(role, permissions);
  const canRecord = canRecordPayments(role, permissions);
  const canReview = canReviewDuplicates(role, permissions);

  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [moreFilters, setMoreFilters] = useState(false);
  // The invoice search is sent 300 ms after typing stops.
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]);
  const [reloadKey, setReloadKey] = useState(0);

  const [data, setData] = useState<Page<BillBalance> | null>(null);
  const [error, setError] = useState("");
  const [loadedKey, setLoadedKey] = useState("");
  const [suppliers, setSuppliers] = useState<SupplierBalance[]>([]);
  const [summary, setSummary] = useState<BillSummary | null>(null);

  const [duplicates, setDuplicates] = useState<PossibleDuplicate[] | null>(null);
  const [duplicatesKey, setDuplicatesKey] = useState(0);
  const [viewing, setViewing] = useState<number | null>(null);
  const [paying, setPaying] = useState<BillBalance | null>(null);

  const filtersInvalid =
    Boolean(filters.dateFrom && filters.dateTo) && filters.dateFrom > filters.dateTo;
  const url = listUrl(filters, search, page, pageSize);
  const requestKey = `${url}#${reloadKey}`;
  const loading = loadedKey !== requestKey;

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(filters.search.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [filters.search]);

  useEffect(() => {
    if (filtersInvalid) return;
    let active = true;

    api
      .get<Page<BillBalance>>(url)
      .then((response) => {
        if (!active) return;
        setData(response);
        setError("");
      })
      .catch((err: unknown) => {
        if (active) setError(errorMessage(err, "Unable to load supplier bills."));
      })
      .finally(() => {
        if (active) setLoadedKey(requestKey);
      });

    return () => {
      active = false;
    };
  }, [url, requestKey, filtersInvalid]);

  // Bills flagged as possible duplicates: a badge in the list, and the
  // "Possible duplicates" view. Refreshed after a review or a payment.
  useEffect(() => {
    let active = true;
    api
      .get<{ items: PossibleDuplicate[] }>(POSSIBLE_DUPLICATES_ENDPOINT)
      .then((response) => {
        if (active) setDuplicates(response.items);
      })
      .catch(() => {
        if (active) setDuplicates([]);
      });
    return () => {
      active = false;
    };
  }, [duplicatesKey, reloadKey]);

  const flagged = new Set((duplicates ?? []).map((item) => item.purchase_id));
  const duplicateRows = (duplicates ?? []).filter(
    (item) =>
      (!filters.supplierId || String(item.supplier_id) === filters.supplierId) &&
      (!filters.dateFrom || item.purchase_date >= filters.dateFrom) &&
      (!filters.dateTo || item.purchase_date <= filters.dateTo) &&
      (!search || item.invoice_number.toLowerCase().includes(search.toLowerCase()))
  );

  // Campus-wide figures for the summary strip (supplier and date filters
  // apply; the status filters do not, so the tiles stay comparable).
  useEffect(() => {
    if (filtersInvalid) return;
    let active = true;
    const params = new URLSearchParams();
    if (filters.supplierId) params.set("supplier_id", filters.supplierId);
    if (filters.dateFrom) params.set("date_from", filters.dateFrom);
    if (filters.dateTo) params.set("date_to", filters.dateTo);
    api
      .get<BillSummary>(`${ENDPOINTS.supplierBillSummary}?${params}`)
      .then((response) => {
        if (active) setSummary(response);
      })
      .catch(() => {
        if (active) setSummary(null);
      });
    return () => {
      active = false;
    };
  }, [filters.supplierId, filters.dateFrom, filters.dateTo, filtersInvalid, reloadKey]);

  // Suppliers that have bills, for the filter.
  useEffect(() => {
    let active = true;
    fetchAllPages<SupplierBalance>(ENDPOINTS.supplierBalances)
      .then(({ items }) => {
        if (active) {
          setSuppliers(
            [...items].sort((a, b) =>
              (a.supplier_name ?? "").localeCompare(b.supplier_name ?? "")
            )
          );
        }
      })
      .catch(() => {
        // The list still works without the supplier filter.
      });
    return () => {
      active = false;
    };
  }, [reloadKey]);

  function update<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters((current) => ({ ...current, [key]: value }));
    if (key !== "search") setPage(1);
  }

  const extraFilterCount = [filters.payment, filters.dateFrom, filters.dateTo, filters.linked].filter(Boolean).length
    + (filters.sort !== NO_FILTERS.sort ? 1 : 0);

  const hasFilters =
    filters.supplierId !== "" ||
    filters.scope !== "all" ||
    filters.dateFrom !== "" ||
    filters.dateTo !== "" ||
    filters.search.trim() !== "" ||
    filters.payment !== "" ||
    filters.linked !== "" ||
    filters.sort !== NO_FILTERS.sort;

  function toggle(key: "payment", value: string) {
    setFilters((current) => ({ ...current, scope: "all", [key]: current[key] === value ? "" : value }));
    setPage(1);
  }

  return (
    <div className="space-y-6 pb-6">
      <PageHeader
        eyebrow="Purchasing"
        icon={FileText}
        title="Supplier bills"
        description="What each supplier billed, what is paid and what is still owed."
        actions={
          canEnter ? (
            <Link href="/dashboard/supplier-bills/new" className={linkButton}>
              <FilePlus2 size={15} aria-hidden />
              New bill
            </Link>
          ) : undefined
        }
      />

      <SummaryStrip
        loading={!summary}
        tiles={[
          { key: "billed", label: "Total billed", value: formatRupees(summary?.total_billed), tone: "brand",
            hint: `${summary?.total_bills ?? 0} bills · ${summary?.recorded_this_month ?? 0} this month` },
          {
            key: "outstanding", label: "Outstanding", value: formatRupees(summary?.outstanding),
            hint: `${formatRupees(summary?.amount_paid)} paid`,
            tone: toAmount(summary?.outstanding) > 0 ? "warning" : "neutral",
            onClick: () => toggle("payment", "UNPAID"), active: filters.payment === "UNPAID",
          },
          {
            key: "overdue", label: "Overdue", value: String(summary?.overdue_bills ?? 0),
            hint: summary?.overdue_bills ? formatRupees(summary.overdue_amount) : "None",
            tone: summary?.overdue_bills ? "danger" : "neutral",
            onClick: () => toggle("payment", "OVERDUE"), active: filters.payment === "OVERDUE",
          },
          {
            key: "partly", label: "Partly paid", value: String(summary?.partially_paid_bills ?? 0), tone: "warning",
            onClick: () => toggle("payment", "PARTIALLY_PAID"), active: filters.payment === "PARTIALLY_PAID",
          },
        ]}
      />

      <Card>
        <div className="space-y-3 border-b border-slate-100 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              label="Bills to show"
              value={filters.scope}
              onChange={(value) => update("scope", value)}
              options={[
                { value: "all", label: "All bills" },
                { value: "open", label: "Unpaid" },
                { value: "duplicates", label: "Possible duplicates", count: duplicates?.length },
              ]}
            />
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <div className="w-56">
                <TextInput aria-label="Search invoice number" type="search" placeholder="Search invoice number"
                  value={filters.search} onChange={(event) => update("search", event.target.value)} />
              </div>
              <div className="w-52">
                <SearchSelect
                  id="bill-supplier"
                  value={filters.supplierId}
                  noun="suppliers"
                  emptyLabel="All suppliers"
                  options={suppliers.map((row) => ({
                    value: String(row.supplier_id),
                    label: row.supplier_name ?? `Supplier #${row.supplier_id}`,
                  }))}
                  onChange={(value) => update("supplierId", value)}
                />
              </div>
              <Button variant={moreFilters ? "primary" : "secondary"} size="sm" icon={<SlidersHorizontal size={14} aria-hidden />}
                aria-expanded={moreFilters} onClick={() => setMoreFilters((v) => !v)}>
                Filters{extraFilterCount ? ` · ${extraFilterCount}` : ""}
              </Button>
              {hasFilters && (
                <Button variant="ghost" size="sm" icon={<X size={14} aria-hidden />}
                  onClick={() => { setFilters(NO_FILTERS); setPage(1); }}>
                  Clear
                </Button>
              )}
            </div>
          </div>

          {moreFilters && (
            <div className="grid grid-cols-1 gap-3 rounded-xl bg-slate-50 p-3 sm:grid-cols-2 lg:grid-cols-5" data-more-filters>
              <Field label="Payment">
                {({ id }) => (
                  <SelectInput id={id} value={filters.payment} onChange={(event) => update("payment", event.target.value)}>
                    <option value="">Any</option>
                    <option value="UNPAID">Unpaid</option>
                    <option value="PARTIALLY_PAID">Partly paid</option>
                    <option value="PAID">Paid</option>
                    <option value="OVERDUE">Overdue</option>
                  </SelectInput>
                )}
              </Field>
              <Field label="From">
                {({ id }) => (
                  <TextInput id={id} type="date" value={filters.dateFrom} max={filters.dateTo || undefined}
                    onChange={(event) => update("dateFrom", event.target.value)} />
                )}
              </Field>
              <Field label="To" error={filtersInvalid ? "Must be on or after the From date." : undefined}>
                {({ id, describedBy }) => (
                  <TextInput id={id} type="date" aria-describedby={describedBy} aria-invalid={filtersInvalid}
                    value={filters.dateTo} min={filters.dateFrom || undefined}
                    onChange={(event) => update("dateTo", event.target.value)} />
                )}
              </Field>
              <Field label="Purchase order">
                {({ id }) => (
                  <SelectInput id={id} value={filters.linked} onChange={(event) => update("linked", event.target.value)}>
                    <option value="">Any</option>
                    <option value="yes">Against an order</option>
                    <option value="no">Without an order</option>
                  </SelectInput>
                )}
              </Field>
              <Field label="Sort by">
                {({ id }) => (
                  <SelectInput id={id} value={filters.sort} onChange={(event) => update("sort", event.target.value)}>
                    {SORTS.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </SelectInput>
                )}
              </Field>
            </div>
          )}
        </div>

        {filtersInvalid ? (
          <EmptyState
            icon={CalendarDays}
            title="Check the date range"
            description="The From date must be on or before the To date."
          />
        ) : filters.scope === "duplicates" ? (
          duplicates === null ? (
            <TableSkeleton rows={3} columns={5} />
          ) : duplicateRows.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="No possible duplicates"
              description="No bill shares a supplier and an invoice number (ignoring case, spaces and punctuation) with another, or every match has been reviewed."
            />
          ) : (
            <Table minWidth="760px">
              <THead>
                <tr>
                  <TH>Invoice</TH>
                  <TH>Supplier</TH>
                  <TH>Bill date</TH>
                  <TH align="right">Total</TH>
                  <TH>Similar invoices</TH>
                </tr>
              </THead>
              <TBody>
                {duplicateRows.map((item) => (
                  <TR key={item.purchase_id}>
                    <TD>
                      <button
                        type="button"
                        onClick={() => setViewing(item.purchase_id)}
                        className="rounded font-medium text-brand-600 hover:text-brand-700 hover:underline"
                      >
                        {item.invoice_number}
                      </button>
                    </TD>
                    <TD className="text-slate-900">
                      {item.supplier_name ?? `Supplier #${item.supplier_id}`}
                    </TD>
                    <TD className="whitespace-nowrap">{formatDay(item.purchase_date)}</TD>
                    <TD align="right">{formatRupees(item.grand_total)}</TD>
                    <TD className="text-slate-600">
                      {item.possible_duplicates.map((bill) => bill.invoice_number).join(", ")}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          )
        ) : error && !loading ? (
          <ErrorState
            title="Couldn't load supplier bills"
            message={error}
            onRetry={() => setReloadKey((key) => key + 1)}
          />
        ) : !data ? (
          <TableSkeleton rows={6} columns={7} />
        ) : data.items.length === 0 ? (
          <EmptyState
            icon={FileText}
            title={hasFilters ? "No bills match these filters" : "No supplier bills yet"}
            description={
              hasFilters
                ? "Try another supplier, invoice number or date range."
                : canEnter
                  ? "Enter the first bill received from a supplier."
                  : "Bills will appear here once they are entered."
            }
            action={
              !hasFilters && canEnter ? (
                <Link href="/dashboard/supplier-bills/new" className={linkButton}>
                  <FilePlus2 size={15} aria-hidden />
                  New bill
                </Link>
              ) : undefined
            }
          />
        ) : (
          <div
            className={loading ? "opacity-60 transition-opacity" : undefined}
            aria-busy={loading}
          >
            <Table minWidth="1080px">
              <THead>
                <tr>
                  <TH>Bill date</TH>
                  <TH>Invoice</TH>
                  <TH>Supplier</TH>
                  <TH>Purchase order</TH>
                  <TH>Due</TH>
                  <TH align="right">Total</TH>
                  <TH align="right">Paid</TH>
                  <TH align="right">Outstanding</TH>
                  <TH>Payment</TH>
                </tr>
              </THead>
              <TBody>
                {data.items.map((bill) => (
                  <TR key={bill.purchase_id}>
                    <TD className="whitespace-nowrap">{formatDay(bill.purchase_date)}</TD>
                    <TD className="whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setViewing(bill.purchase_id)}
                        className="rounded text-left font-medium text-brand-700 hover:text-brand-800 hover:underline"
                      >
                        {bill.invoice_number}
                      </button>
                      {flagged.has(bill.purchase_id) && (
                        <Badge tone="warning" dot className="ml-2">
                          Possible duplicate
                        </Badge>
                      )}
                    </TD>
                    <TD className="whitespace-nowrap text-slate-900">
                      {bill.supplier_name ?? `Supplier #${bill.supplier_id}`}
                    </TD>
                    <TD className="whitespace-nowrap text-slate-600">
                      {bill.purchase_order_number ?? <span className="text-slate-400">—</span>}
                    </TD>
                    <TD className="whitespace-nowrap">
                      {bill.due_date ? (
                        <span className={bill.overdue ? "font-medium text-red-700" : undefined}>
                          {formatDay(bill.due_date)}
                          {bill.overdue && <span className="block text-xs">Overdue</span>}
                        </span>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </TD>
                    <TD align="right" className="whitespace-nowrap tabular-nums">
                      {formatRupees(bill.grand_total)}
                      {toAmount(bill.tax_amount) > 0 && (
                        <span className="block text-xs text-slate-500">incl. {formatRupees(bill.tax_amount)} tax</span>
                      )}
                    </TD>
                    <TD align="right" className="tabular-nums">{formatRupees(bill.paid_total)}</TD>
                    <TD align="right" className="font-semibold text-slate-900 tabular-nums">
                      {formatRupees(bill.outstanding)}
                    </TD>
                    <TD>
                      <PaymentStatusBadge status={bill.payment_status} />
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>

            <Pagination
              page={data.page}
              pageCount={data.total_pages}
              total={data.total}
              pageSize={data.page_size}
              noun="bills"
              onPageChange={setPage}
              pageSizeOptions={PAGE_SIZES}
              onPageSizeChange={(size) => {
                setPageSize(size);
                setPage(1);
              }}
            />
          </div>
        )}
      </Card>

      {viewing !== null && (
        <BillDetailModal
          purchaseId={viewing}
          canRecord={canRecord}
          canUpload={canEnter}
          canReview={canReview}
          reloadKey={reloadKey}
          onClose={() => setViewing(null)}
          onRecordPayment={(bill) => setPaying(bill)}
          onDuplicateReviewed={() => setDuplicatesKey((key) => key + 1)}
        />
      )}

      {paying && (
        <RecordPaymentModal
          bill={paying}
          onClose={() => setPaying(null)}
          onRecorded={() => {
            setPaying(null);
            setReloadKey((key) => key + 1);
          }}
        />
      )}
    </div>
  );
}
