"use client";

import Link from "next/link";
import { Check, ClipboardCheck, FileText, PackageCheck, Send, Wallet, type LucideIcon } from "lucide-react";

import { formatDay } from "@/lib/payments";
import type { OrderTracking } from "@/lib/purchaseOrders";
import { cn } from "@/components/ui/cn";

type Step = { key: string; label: string; detail: string; icon: LucideIcon; state: "done" | "current" | "todo" };

/** Where a purchase order stands: placed, delivered, billed, paid, with the
 * task currently tracking it (each stage's task is created and completed
 * automatically). Every state is written out, never colour alone. */
export default function OrderTracker({ tracking, expectedDate, cancelled }: {
  tracking: OrderTracking; expectedDate: string | null; cancelled: boolean;
}) {
  const { placed, receiving, billed, payment } = tracking;
  const delivered = receiving === "RECEIVED";
  const paid = payment === "PAID";
  const steps: Step[] = [
    { key: "placed", label: "Order placed", icon: Send, detail: placed ? "Sent to the supplier" : "Still a draft",
      state: placed ? "done" : "current" },
    { key: "delivered", label: "Delivery", icon: PackageCheck,
      detail: delivered ? "Delivery reached" : receiving === "PARTLY_RECEIVED" ? "Partly received"
        : expectedDate ? `Expected ${formatDay(expectedDate)}` : "Awaiting delivery",
      state: delivered ? "done" : placed ? "current" : "todo" },
    { key: "billed", label: "Bill", icon: FileText, detail: billed ? "Bill recorded" : "No bill yet",
      state: billed ? "done" : placed && (delivered || receiving === "PARTLY_RECEIVED") ? "current" : "todo" },
    { key: "paid", label: "Payment", icon: Wallet,
      detail: paid ? "Paid in full" : payment === "PARTLY_PAID" ? "Partly paid"
        : tracking.next_due_date ? `Due ${formatDay(tracking.next_due_date)}` : billed ? "Not paid yet" : "After the bill",
      state: paid ? "done" : billed ? "current" : "todo" },
  ];

  return (
    <section className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-card" data-order-tracker>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[15px] font-semibold text-slate-900">Order tracking</h2>
        {cancelled && <span className="text-xs font-medium text-red-700">Cancelled: no further steps</span>}
      </div>
      <ol className="grid gap-3 sm:grid-cols-4">
        {steps.map((step, i) => {
          const Icon = step.state === "done" ? Check : step.icon;
          return (
            <li key={step.key} className="relative flex items-start gap-3 sm:flex-col sm:items-stretch" data-step={step.key} data-state={step.state}>
              <div className="flex items-center gap-2">
                <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-full border-2",
                  step.state === "done" ? "border-emerald-600 bg-emerald-600 text-white"
                    : step.state === "current" && !cancelled ? "border-brand-600 bg-brand-50 text-brand-700 ring-4 ring-brand-100"
                      : "border-slate-200 bg-white text-slate-400")}>
                  <Icon size={16} aria-hidden />
                </span>
                {i < steps.length - 1 && (
                  <span aria-hidden className={cn("hidden h-0.5 flex-1 rounded-full sm:block",
                    step.state === "done" ? "bg-emerald-500" : "bg-slate-200")} />
                )}
              </div>
              <div className="min-w-0">
                <p className={cn("text-sm font-semibold", step.state === "todo" ? "text-slate-500" : "text-slate-900")}>{step.label}</p>
                <p className="text-xs text-slate-500">{step.detail}</p>
              </div>
            </li>
          );
        })}
      </ol>
      {tracking.task && !cancelled && (
        <div className="mt-4 flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 px-3.5 py-2.5 text-sm">
          <ClipboardCheck size={15} aria-hidden className="text-brand-700" />
          <span className="text-slate-600">Current task:</span>
          <Link href="/dashboard/system-tasks" className="font-medium text-slate-900 hover:underline">{tracking.task.title}</Link>
          <span className="text-xs text-slate-500">
            {tracking.task.assigned_to ? `· ${tracking.task.assigned_to}` : ""}
            {tracking.task.due_date ? ` · due ${formatDay(tracking.task.due_date)}` : ""}
          </span>
        </div>
      )}
    </section>
  );
}
