"use client";

import { useState } from "react";
import type { SubmitEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api/client";
import { PLATFORM_API } from "@/lib/platform";
import { CONSOLE_HOME, PORTAL_LOGIN, rememberPortal, type Portal } from "@/lib/platformPortal";
import PasswordInput from "@/components/auth/PasswordInput";
import BrandMark from "@/components/brand/BrandMark";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import Input from "@/components/ui/Input";

const COPY: Record<Portal, {
  eyebrow: string; title: string; who: string; panel: [string, string]; blurb: string; submit: string;
  other: { text: string; href: string; label: string };
}> = {
  platform: {
    eyebrow: "Platform", title: "Platform sign-in",
    who: "For Platform Super Admins who manage every organisation.",
    panel: ["One platform.", "Every organisation, kept apart."],
    blurb: "Manage organisations and their campuses, and keep the platform healthy. Kitchen operations stay with each campus.",
    submit: "Sign in to the platform",
    other: { text: "Organisation Admin?", href: PORTAL_LOGIN.organisation, label: "Organisation sign-in" },
  },
  organisation: {
    eyebrow: "Organisation", title: "Organisation sign-in",
    who: "For Organisation Admins. You see your own organisation and its campuses.",
    panel: ["Your organisation.", "Every campus at a glance."],
    blurb: "See how each of your campuses is operating: people served, records kept, waste logged and open tasks. Kitchen work stays with each campus.",
    submit: "Sign in to your organisation",
    other: { text: "Platform Super Admin?", href: PORTAL_LOGIN.platform, label: "Platform sign-in" },
  },
};

/**
 * Sign-in for platform-level accounts (7 Dec 2026). One component, two entry
 * pages: the API accepts each account only on its own page (same session,
 * throttle and audit). After sign-in it always opens the console home, never
 * a URL taken from the address bar. There is no registration here.
 */
export default function PlatformSignIn({ portal }: { portal: Portal }) {
  const router = useRouter();
  const copy = COPY[portal];
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      await api.post(`${PLATFORM_API}/auth/login`, { email, password, portal });
      rememberPortal(portal);
      router.replace(CONSOLE_HOME[portal]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="grid min-h-screen bg-slate-50 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]" data-portal={portal}>
      <section aria-hidden className="relative m-3 hidden flex-col justify-between overflow-hidden rounded-[1.5rem] bg-[#171a18] p-12 text-[#f0f0eb] lg:flex">
        <div className="flex items-center gap-3">
          <BrandMark className="rounded-[10px] ring-1 ring-white/15" />
          <span className="leading-tight">
            <span className="block text-lg font-semibold tracking-tight">Kitchen Copilot</span>
            <span className="block text-[10px] font-semibold tracking-[0.18em] text-[#f0f0eb]/60 uppercase">{portal === "platform" ? "Organisation platform" : "Organisation admins"}</span>
          </span>
        </div>
        <div className="max-w-md">
          <p className="text-[2.6rem] leading-[1.05] font-semibold tracking-tight">{copy.panel[0]}<br />{copy.panel[1]}</p>
          <p className="mt-4 text-[#f0f0eb]/70">{copy.blurb}</p>
        </div>
        <p className="text-xs text-[#f0f0eb]/50">Every sign-in and action is recorded in the platform audit log.</p>
      </section>

      <section className="flex items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-sm">
          <Link href="/" className="mb-8 flex items-center gap-2 lg:hidden" aria-label="Kitchen Copilot home">
            <BrandMark className="h-8 w-8" /><span className="text-sm font-semibold">Kitchen Copilot</span>
          </Link>
          <p className="text-[11px] font-semibold tracking-[0.16em] text-slate-500 uppercase">{copy.eyebrow}</p>
          <h1 className="mt-1 text-[1.9rem] leading-tight font-semibold tracking-tight text-slate-900">{copy.title}</h1>
          <p className="mt-2 text-sm text-slate-600">{copy.who} Campus staff sign in on the <Link href="/login" className="font-medium text-slate-900 underline">campus sign-in</Link>.</p>
          {error && <Alert tone="error" className="mt-6">{error}</Alert>}
          <form onSubmit={submit} className="mt-6 space-y-5" data-platform-login={portal}>
            <Input label="Email address" type="email" autoComplete="username" required autoFocus
              value={email} onChange={(event) => setEmail(event.target.value)} />
            <PasswordInput label="Password" autoComplete="current-password" required
              value={password} onChange={(event) => setPassword(event.target.value)} />
            <Button type="submit" block loading={loading}>{copy.submit}</Button>
          </form>
          <p className="mt-6 text-sm text-slate-600">{copy.other.text} <Link href={copy.other.href} className="font-medium text-slate-900 underline">{copy.other.label}</Link></p>
          <p className="mt-3 text-xs leading-relaxed text-slate-500">Sessions end after a period set by the operator; sign in again when asked. There is no self-registration. Forgot your password? <Link href="/forgot-password" className="underline">Reset it</Link>.</p>
        </div>
      </section>
    </main>
  );
}
