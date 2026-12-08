import BrandMark from "@/components/brand/BrandMark";
import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowRight, BellRing, Bot, Building2, CheckCircle2, ChefHat, ClipboardCheck, FileSpreadsheet, History, LockKeyhole,
  Package, ShieldCheck, ShoppingCart, Trash2, UsersRound, Utensils,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export const metadata: Metadata = {
  title: "Kitchen Copilot — campus kitchen and mess management",
  description: "Stock, purchases, headcount, consumption, food waste and alerts for campus kitchens, in one workspace.",
};

/* Public landing page (owner request 7 Dec 2026). Shown before sign-in and
 * separate from the app. Every statement describes something the product
 * does today; there are no testimonials, client logos, figures or
 * certifications. */

type Feature = { icon: LucideIcon; title: string; body: string; points: string[] };

const FEATURES: Feature[] = [
  {
    icon: Package, title: "Inventory",
    body: "Every receipt, issue and adjustment is posted to a stock ledger that is never rewritten; corrections are recorded as reversals.",
    points: ["Low-stock and out-of-stock watch", "Expiry dates recorded when goods arrive", "Stock counts and adjustments with approval"],
  },
  {
    icon: UsersRound, title: "Headcount and consumption",
    body: "Record what each meal used against the day's menu, for breakfast, lunch, evening snack, dinner or another occasion.",
    points: ["Daily headcount per meal", "Ingredients issued straight from stock", "Edits and removals kept in the audit log"],
  },
  {
    icon: ShoppingCart, title: "Purchases and suppliers",
    body: "Purchase orders, supplier bills, receipts and payments in one flow, with each supplier's history beside it.",
    points: ["Purchase orders and goods received", "Bills, payments and what is still owed", "Price history by item and supplier"],
  },
  {
    icon: Trash2, title: "Food waste",
    body: "Log waste by item and reason so the kitchen can see what is thrown away, and why, before it becomes a habit.",
    points: ["Reasons such as spoilage, overproduction or plate waste", "Cost of waste from stock prices", "Waste reports by period"],
  },
  {
    icon: BellRing, title: "Alerts and automation",
    body: "Rules watch stock, expiry, purchases and waste on a schedule, then notify the right people or create a task.",
    points: ["Email and in-app notifications", "Tasks, acknowledgements and escalation", "A preview before any rule goes live"],
  },
  {
    icon: Bot, title: "AI copilot",
    body: "Ask in plain words for a summary or a draft. Anything that would change records is prepared as a proposal and waits for a person to approve it.",
    points: ["Answers from the campus's own records", "Proposals, never silent changes", "Approval rights follow each person's role"],
  },
];

const BENEFITS: { icon: LucideIcon; title: string; body: string }[] = [
  { icon: Building2, title: "Each campus on its own", body: "A campus sees only its own stock, people and records." },
  { icon: ShieldCheck, title: "Roles that fit the kitchen", body: "Admins manage the campus, Kitchen Managers run operations, staff see what they are given." },
  { icon: History, title: "A complete audit trail", body: "Who changed what, and when, is recorded for every change that matters." },
  { icon: FileSpreadsheet, title: "Reports you can hand over", body: "Inventory, purchases, consumption, waste and more, exported to Excel or PDF." },
];

const STEPS = [
  { title: "Record", body: "Receipts, meals served, waste and payments are entered where the work happens." },
  { title: "Watch", body: "Stock levels, expiry dates, open orders and bills are tracked as they change." },
  { title: "Act", body: "The right person is told, a task is created, and every decision is recorded." },
];

const MEALS = ["Breakfast", "Lunch", "Evening snack", "Dinner"];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-white focus:px-3 focus:py-2">Skip to content</a>

      <header className="sticky top-0 z-40 border-b border-slate-200/70 bg-slate-50/85 backdrop-blur">
        <nav className="mx-auto flex h-16 max-w-6xl items-center gap-6 px-4 sm:px-6" aria-label="Main">
          <Link href="/" className="flex items-center gap-2.5">
            <BrandMark className="h-9 w-9" />
            <span className="text-[15px] font-semibold tracking-tight">Kitchen Copilot</span>
          </Link>
          <div className="ml-auto hidden items-center gap-6 text-sm text-slate-600 md:flex">
            <a href="#features" className="hover:text-slate-900">Features</a>
            <a href="#how" className="hover:text-slate-900">How it works</a>
            <a href="#trust" className="hover:text-slate-900">Security</a>
          </div>
          <Link href="/login" className="ml-auto inline-flex items-center gap-2 rounded-xl bg-[#202522] px-4 py-2 text-sm font-medium text-[#f0f0eb] transition-colors hover:bg-[#383e37] md:ml-0">
            <LockKeyhole size={15} aria-hidden /> Sign in
          </Link>
        </nav>
      </header>

      <main id="main">
        {/* Hero */}
        <section className="relative overflow-hidden">
          <div aria-hidden className="pointer-events-none absolute inset-0"
            style={{ background: "radial-gradient(44rem 26rem at 85% -10%, rgb(217 241 141 / 0.45), transparent 65%)" }} />
          <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-4 pt-16 pb-20 sm:px-6 md:pt-24 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
            <div className="kc-rise">
              <p className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-600">
                <Utensils size={13} aria-hidden className="text-brand-600" /> For campus kitchens and messes
              </p>
              <h1 className="mt-5 text-[2.5rem] leading-[1.05] font-semibold tracking-tight sm:text-[3.4rem]">
                Run the kitchen from one place, <span className="text-brand-700">store room to serving counter.</span>
              </h1>
              <p className="mt-5 max-w-xl text-base leading-relaxed text-slate-600 sm:text-lg">
                Kitchen Copilot keeps stock, purchases, headcount, consumption, food waste and alerts together, so the people who
                run the mess can see what is happening and act on it.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Link href="/login" className="inline-flex items-center gap-2 rounded-xl bg-[#202522] px-5 py-3 text-sm font-semibold text-[#f0f0eb] shadow-sm transition-transform hover:-translate-y-0.5">
                  Sign in to your campus <ArrowRight size={16} aria-hidden />
                </Link>
                <a href="#features" className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-800 transition-colors hover:border-slate-400">
                  See what it does
                </a>
              </div>
              <p className="mt-4 text-xs text-slate-500">Accounts are created by your campus admin.</p>
            </div>

            {/* An illustration of a kitchen day: no figures, only the shape of the work. */}
            <div className="kc-rise [animation-delay:120ms]" aria-hidden>
              <div className="rounded-[1.5rem] border border-slate-200 bg-white p-5 shadow-raised">
                <div className="flex items-center justify-between border-b border-slate-100 pb-4">
                  <div>
                    <p className="text-[11px] font-semibold tracking-[0.14em] text-slate-500 uppercase">Today</p>
                    <p className="mt-0.5 text-base font-semibold">The kitchen day</p>
                  </div>
                  <span className="rounded-full bg-[#d9f18d] px-2.5 py-1 text-xs font-semibold text-[#202522]">Live</span>
                </div>
                <ol className="mt-4 grid grid-cols-2 gap-2">
                  {MEALS.map((m, i) => (
                    <li key={m} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5">
                      <p className="text-xs text-slate-500">Meal {i + 1}</p>
                      <p className="text-sm font-medium">{m}</p>
                    </li>
                  ))}
                </ol>
                <ul className="mt-4 space-y-2">
                  {[
                    { icon: Package, text: "Stock below minimum is flagged", tone: "text-amber-600" },
                    { icon: ClipboardCheck, text: "A purchase order is ready to receive", tone: "text-brand-600" },
                    { icon: Bot, text: "Copilot proposal waiting for approval", tone: "text-slate-500" },
                  ].map(({ icon: Icon, text, tone }) => (
                    <li key={text} className="flex items-center gap-3 rounded-xl border border-slate-100 px-3 py-2.5 text-sm">
                      <Icon size={16} className={tone} /> {text}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        {/* Features */}
        <section id="features" className="scroll-mt-20 border-t border-slate-200/70 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
            <div className="kc-reveal max-w-2xl">
              <p className="text-xs font-semibold tracking-[0.16em] text-brand-700 uppercase">What it covers</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Everything the mess runs on, connected.</h2>
              <p className="mt-3 text-slate-600">A meal recorded takes ingredients out of stock; a bill received updates what is owed; an alert can become a task.</p>
            </div>
            <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map(({ icon: Icon, title, body, points }) => (
                <li key={title} className="kc-reveal flex flex-col rounded-2xl border border-slate-200 bg-slate-50 p-6 transition-colors hover:border-slate-300">
                  <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#202522] text-[#d9f18d]"><Icon size={20} aria-hidden /></span>
                  <h3 className="mt-5 text-lg font-semibold">{title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600">{body}</p>
                  <ul className="mt-4 space-y-1.5 text-sm text-slate-700">
                    {points.map((p) => (
                      <li key={p} className="flex gap-2"><CheckCircle2 size={15} aria-hidden className="mt-0.5 shrink-0 text-brand-600" />{p}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* How it works */}
        <section id="how" className="scroll-mt-20">
          <div className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
            <div className="kc-reveal max-w-2xl">
              <p className="text-xs font-semibold tracking-[0.16em] text-brand-700 uppercase">How it works</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Record, watch, act.</h2>
            </div>
            <ol className="mt-10 grid gap-4 md:grid-cols-3">
              {STEPS.map((s, i) => (
                <li key={s.title} className="kc-reveal rounded-2xl border border-slate-200 bg-white p-6">
                  <span className="font-mono text-sm text-slate-400">0{i + 1}</span>
                  <h3 className="mt-3 text-xl font-semibold">{s.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600">{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Benefits */}
        <section id="trust" className="scroll-mt-20 bg-[#202522] text-[#f0f0eb]">
          <div className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
            <div className="kc-reveal max-w-2xl">
              <p className="text-xs font-semibold tracking-[0.16em] text-[#d9f18d] uppercase">Why kitchens use it</p>
              <h2 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Built for the way a campus is run.</h2>
            </div>
            <ul className="mt-10 grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
              {BENEFITS.map(({ icon: Icon, title, body }) => (
                <li key={title} className="kc-reveal">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 text-[#d9f18d] ring-1 ring-white/15"><Icon size={19} aria-hidden /></span>
                  <h3 className="mt-4 font-semibold">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-[#f0f0eb]/70">{body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Closing call to action */}
        <section className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
          <div className="kc-reveal flex flex-col items-start gap-6 rounded-[1.75rem] bg-[#d9f18d] p-8 text-[#202522] sm:p-12 md:flex-row md:items-center md:justify-between">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Ready for today&apos;s service?</h2>
              <p className="mt-2 text-[#202522]/75">Sign in with the account your campus admin set up for you.</p>
            </div>
            <Link href="/login" className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-[#202522] px-5 py-3 text-sm font-semibold text-[#f0f0eb] transition-transform hover:-translate-y-0.5">
              Sign in <ArrowRight size={16} aria-hidden />
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-8 text-sm text-slate-500 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p className="flex items-center gap-2"><ChefHat size={16} aria-hidden className="text-slate-400" /> Kitchen Copilot · Kitchen and mess management</p>
          <nav className="flex flex-wrap gap-x-5 gap-y-2" aria-label="Footer">
            <Link href="/login" className="hover:text-slate-900">Sign in</Link>
            <Link href="/forgot-password" className="hover:text-slate-900">Forgot password</Link>
            <Link href="/organisation/login" className="hover:text-slate-900">Organisation sign-in</Link>
            <Link href="/platform/login" className="hover:text-slate-900">Platform sign-in</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
