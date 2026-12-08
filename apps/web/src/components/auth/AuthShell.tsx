import BrandMark from "@/components/brand/BrandMark";
import type { ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, BellRing, Bot, Package, UsersRound } from "lucide-react";

const MODULES = [
  { icon: Package, title: "Stock, purchases and suppliers", body: "A stock ledger that is never rewritten; bills, receipts and payments in one place." },
  { icon: UsersRound, title: "Headcount and consumption", body: "What each meal used, recorded against the day's menu." },
  { icon: BellRing, title: "Alerts and tasks", body: "Low stock, expiry and overdue orders reach the right person." },
  { icon: Bot, title: "Kitchen Copilot", body: "Ask in plain words; every change waits for a person to approve it." },
];

/**
 * The signed-out layout shared by sign-in and the password pages (restyled
 * 7 Dec 2026 to match the public landing page): a brand panel on wide
 * screens, the form column everywhere. Layout only; no sign-in logic here.
 */
export default function AuthShell({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <main className="grid min-h-screen bg-slate-50 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
      <section
        aria-hidden
        className="relative m-3 hidden overflow-hidden rounded-[1.75rem] bg-[#202522] p-12 text-[#f0f0eb] lg:flex lg:flex-col lg:justify-between"
      >
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(40rem 24rem at 0% 0%, rgb(217 241 141 / 0.16), transparent 60%), radial-gradient(30rem 22rem at 100% 100%, rgb(217 241 141 / 0.08), transparent 60%)",
          }}
        />

        <div className="relative flex items-center gap-3">
          <BrandMark className="rounded-[10px] ring-1 ring-white/15" />
          <div className="leading-tight">
            <p className="text-lg font-semibold tracking-tight">Kitchen Copilot</p>
            <p className="text-xs text-[#f0f0eb]/65">Kitchen and mess management</p>
          </div>
        </div>

        <div className="kc-rise relative max-w-md">
          <h2 className="text-[2.3rem] leading-[1.1] font-semibold tracking-tight">
            Store room to serving counter, <span className="text-[#d9f18d]">in one place.</span>
          </h2>
          <ul className="mt-10 space-y-5">
            {MODULES.map(({ icon: Icon, title: moduleTitle, body }) => (
              <li key={moduleTitle} className="flex gap-4">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/8 text-[#d9f18d] ring-1 ring-white/15">
                  <Icon size={17} />
                </div>
                <div>
                  <p className="font-medium">{moduleTitle}</p>
                  <p className="mt-0.5 text-sm text-[#f0f0eb]/65">{body}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-[#f0f0eb]/55">Authorized campus users only</p>
      </section>

      <section className="flex flex-col px-4 py-6 sm:px-8">
        <div className="flex items-center justify-between">
          <Link href="/" className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900">
            <ArrowLeft size={15} aria-hidden /> Home
          </Link>
          <Link href="/" className="flex items-center gap-2 lg:hidden" aria-label="Kitchen Copilot home">
            <BrandMark className="h-8 w-8" />
            <span className="text-sm font-semibold">Kitchen Copilot</span>
          </Link>
        </div>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="kc-rise w-full max-w-sm">
            <div className="mb-8">
              <h1 className="text-[2rem] leading-tight font-semibold tracking-tight text-slate-900">{title}</h1>
              {description && <p className="mt-2 text-sm text-slate-500">{description}</p>}
            </div>

            <div className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-card sm:p-8">{children}</div>

            {footer && <div className="mt-8 text-center text-sm leading-relaxed text-slate-500">{footer}</div>}
          </div>
        </div>
      </section>
    </main>
  );
}
