"use client";

import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity, Building2, Landmark, LayoutDashboard, Loader2, LogOut, Menu, Settings, X,
} from "lucide-react";

import { api, clearCsrfToken } from "@/lib/api/client";
import { PLATFORM_API, type PlatformUser } from "@/lib/platform";
import { CONSOLE_HOME, allowedPath, loginPathFor, portalOf, readPortalHint, rememberPortal, type Portal } from "@/lib/platformPortal";
import BrandMark from "@/components/brand/BrandMark";
import ThemePicker from "@/components/ui/ThemePicker";
import { ToastProvider } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";

// Each account's sections (owner request 7 Dec 2026). Kitchen operations
// are never here: platform accounts cannot open campus screens.
const NAV: Record<Portal, { label: string; href: string; icon: typeof Landmark }[]> = {
  platform: [
    { label: "Organisations", href: "/platform/organizations", icon: Landmark },
    { label: "System Health", href: "/platform/health", icon: Activity },
    { label: "Settings", href: "/platform/settings", icon: Settings },
  ],
  organisation: [
    { label: "Overview", href: "/platform/overview", icon: LayoutDashboard },
    { label: "Campuses", href: "/platform/campuses", icon: Building2 },
    { label: "Settings", href: "/platform/settings", icon: Settings },
  ],
};

const PlatformUserContext = createContext<PlatformUser | null>(null);

export function usePlatformUser(): PlatformUser {
  const user = useContext(PlatformUserContext);
  if (!user) throw new Error("usePlatformUser must be used inside PlatformShell");
  return user;
}

export function isActive(pathname: string, href: string): boolean {
  return href === "/platform" ? pathname === "/platform" : pathname === href || pathname.startsWith(`${href}/`);
}

export async function platformSignOut(): Promise<void> {
  try {
    await api.post(`${PLATFORM_API}/auth/logout`);
  } finally {
    clearCsrfToken();
    window.location.replace(loginPathFor(readPortalHint()));
  }
}

/**
 * The platform console: organisation-level navigation only (never campus
 * screens), its own session (checked with /api/platform/auth/me), and the
 * shared theme. A campus session does not open it and it does not open
 * campus screens.
 */
export default function PlatformShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<PlatformUser | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    let active = true;
    api.get<PlatformUser>(`${PLATFORM_API}/auth/me`)
      .then((u) => { if (!active) return; rememberPortal(portalOf(u)); setUser(u); })
      .catch((err: unknown) => {
        if (!active) return;
        const message = err instanceof Error ? err.message : "";
        if (/d5e8f0b2a314|not available/i.test(message)) setProblem(message);
        else router.replace(loginPathFor(readPortalHint()));
      });
    return () => { active = false; };
  }, [router]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- close the phone menu on navigation
  useEffect(() => { setMenuOpen(false); }, [pathname]);

  // A section outside this account's navigation opens its home instead.
  const portal: Portal | null = user ? portalOf(user) : null;
  const misplaced = portal !== null && !allowedPath(portal, pathname);
  useEffect(() => { if (portal && misplaced) router.replace(CONSOLE_HOME[portal]); }, [portal, misplaced, router]);

  if (problem) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="max-w-md space-y-3 text-center">
          <p className="text-[11px] font-semibold tracking-[0.16em] text-slate-500 uppercase">Platform</p>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Not available on this database yet</h1>
          <p className="text-sm leading-relaxed text-slate-600">{problem}</p>
          <Link href="/login" className="inline-block text-sm font-medium text-slate-900 underline">Go to the campus sign-in</Link>
        </div>
      </main>
    );
  }

  if (!user || !portal || misplaced) {
    return (
      <main className="flex min-h-screen items-center justify-center gap-2.5 bg-slate-50 text-sm text-slate-500" role="status">
        <Loader2 size={16} className="animate-spin" aria-hidden /> Checking your platform session…
      </main>
    );
  }

  const nav = (
    <nav aria-label="Platform navigation">
      <ul className="space-y-0.5">
        {NAV[portal].map(({ label, href, icon: Icon }) => {
          const active = isActive(pathname, href);
          return (
            <li key={href}>
              <Link href={href} aria-current={active ? "page" : undefined}
                className={cn("group flex h-9 items-center gap-3 rounded-lg px-3 text-[13.5px] transition-colors",
                  active ? "bg-[#202522] font-semibold text-[#f0f0eb]" : "font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-950")}>
                <Icon size={16} aria-hidden className={active ? "text-[#d9f18d]" : "text-slate-400 group-hover:text-slate-600"} />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );

  const brand = (
    <Link href={CONSOLE_HOME[portal]} className="flex items-center gap-3 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-4">
      <BrandMark className="h-9 w-9" />
      <span className="leading-tight">
        <span className="block text-[15px] font-semibold tracking-[-0.01em] text-slate-900">Kitchen Copilot</span>
        <span className="block text-[10px] font-medium tracking-[0.14em] text-slate-500 uppercase">{portal === "platform" ? "Platform admin" : "Organisation admin"}</span>
      </span>
    </Link>
  );

  const initials = user.full_name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";
  const current = NAV[portal].find((item) => isActive(pathname, item.href))?.label ?? "Platform";

  return (
    <PlatformUserContext.Provider value={user}>
      <ToastProvider>
        <div className="min-h-screen bg-slate-50" data-platform-shell>
          <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 flex-col border-r border-slate-200 bg-sidebar px-4 py-5 lg:flex">
            {brand}
            <div className="mt-7 flex-1 overflow-y-auto">{nav}</div>
            <div className="flex items-center gap-3 border-t border-slate-200 pt-4">
              <span aria-hidden className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-semibold text-slate-700">{initials}</span>
              <span className="min-w-0 text-xs leading-tight">
                <span className="block truncate font-semibold text-slate-800">{user.full_name}</span>
                <span className="block truncate text-slate-500">{user.email}</span>
              </span>
            </div>
          </aside>

          {menuOpen && (
            <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Platform navigation">
              <button type="button" aria-label="Close navigation" className="absolute inset-0 bg-black/40" onClick={() => setMenuOpen(false)} />
              <div className="relative h-full w-72 max-w-[85vw] bg-sidebar px-4 py-5 shadow-overlay">
                <div className="flex items-center justify-between">{brand}
                  <button type="button" aria-label="Close navigation" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100" onClick={() => setMenuOpen(false)}><X size={18} /></button>
                </div>
                <div className="mt-8">{nav}</div>
              </div>
            </div>
          )}

          <div className="lg:pl-64">
            <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-slate-200/80 bg-slate-50/85 px-4 backdrop-blur-md sm:px-6 lg:px-10">
              <div className="flex min-w-0 items-center gap-2">
                <button type="button" aria-label="Open navigation" className="-ml-2 rounded-xl p-2 text-slate-600 hover:bg-slate-100 lg:hidden" onClick={() => setMenuOpen(true)}><Menu size={20} /></button>
                <span className="rounded-md bg-[#d9f18d] px-2 py-0.5 text-[10.5px] font-semibold tracking-[0.12em] text-[#202522] uppercase">{portal === "platform" ? "Platform" : "Organisation"}</span>
                <span aria-hidden className="hidden text-slate-300 sm:inline">/</span>
                <span className="hidden truncate text-sm font-medium text-slate-700 sm:inline" data-platform-crumb>{current}</span>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <ThemePicker compact />
                <button type="button" disabled={signingOut}
                  onClick={() => { setSigningOut(true); void platformSignOut(); }}
                  className="flex h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-[13px] font-medium text-slate-700 shadow-xs transition-colors hover:border-slate-300 hover:bg-slate-50 disabled:opacity-60">
                  {signingOut ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <LogOut size={15} aria-hidden />}
                  <span className="hidden sm:inline">Sign out</span>
                </button>
              </div>
            </header>
            <main id="main-content" className="mx-auto w-full max-w-[1400px] min-w-0 px-4 py-6 sm:px-6 lg:px-10 lg:py-9">
              {children}
            </main>
          </div>
        </div>
      </ToastProvider>
    </PlatformUserContext.Provider>
  );
}
