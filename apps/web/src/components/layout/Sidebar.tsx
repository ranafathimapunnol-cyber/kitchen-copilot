"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ChevronsLeft,
  ChevronsRight,
  X,
} from "lucide-react";

import { useCampusMedia } from "@/lib/campusMedia";
import { canAccessPath } from "@/lib/auth/permissions";
import { isActivePath, sectionHref, visibleNavGroups as menuFor, type NavGroup } from "@/lib/navigation";
import BrandMark from "@/components/brand/BrandMark";
import { cn } from "@/components/ui/cn";

type SidebarProps = {
  role: string;
  permissions: string[];
  mobileOpen: boolean;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  onClose: () => void;
  /** Counts shown beside nav entries, by href (e.g. new tasks). */
  badges?: Record<string, number>;
};

/** The menu this role may see (canAccessPath decides; `roles` narrows the menu). */
export function visibleNavGroups(role: string, permissions: string[]): NavGroup[] {
  return menuFor(role, permissions, canAccessPath);
}

export default function Sidebar({
  role,
  permissions,
  mobileOpen,
  collapsed,
  onToggleCollapsed,
  onClose,
  badges = {},
}: SidebarProps) {
  const pathname = usePathname();
  const groups = visibleNavGroups(role, permissions);
  const { logo: campusLogo } = useCampusMedia();
  const [logoFailed, setLogoFailed] = useState(false);

  return (
    <aside
      id="app-sidebar"
      aria-label="Main navigation"
      className={cn(
        "fixed inset-y-0 left-0 z-50 flex w-[17rem] flex-col",
        "border-r border-slate-200 bg-white",
        "transition-[transform,visibility,width] duration-300 ease-out",
        "lg:visible lg:translate-x-0",
        collapsed ? "lg:w-[76px]" : "lg:w-[17rem]",
        mobileOpen
          ? "visible translate-x-0 shadow-overlay"
          : "invisible -translate-x-full",
        "print:hidden",
      )}
    >
      {/* Brand */}
      <div
        className={cn(
          "flex h-[76px] shrink-0 items-center justify-between px-5",
          collapsed && "lg:justify-center lg:px-0",
        )}
      >
        <Link
          href="/dashboard"
          onClick={onClose}
          aria-label="Kitchen Copilot home"
          className="flex min-w-0 items-center gap-3"
        >
          {campusLogo && !logoFailed ? (
            <span className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-white">
              {/* eslint-disable-next-line @next/next/no-img-element -- authenticated API image */}
              <img src={campusLogo} alt="Campus logo" className="h-full w-full object-contain p-1" data-campus-logo
                onError={() => setLogoFailed(true)} />
            </span>
          ) : (
            <BrandMark />
          )}

          <span
            className={cn(
              "min-w-0 leading-tight",
              collapsed && "lg:hidden",
            )}
          >
            <span className="block truncate text-[16px] font-bold tracking-tight text-slate-900">
              Kitchen Copilot
            </span>
            <span className="mt-1 block text-[9px] font-semibold tracking-[0.18em] text-slate-500 uppercase">
              Mess management
            </span>
          </span>
        </Link>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close navigation"
          className="rounded-lg p-2 text-slate-500 transition-colors hover:bg-slate-100 lg:hidden"
        >
          <X size={18} />
        </button>
      </div>

      <div className="mx-4 h-px bg-slate-200" />

      {/* Navigation: the ten sections only (4 Dec 2026). A section opens its
          first page this viewer may use; the section's other pages are tabs
          at the top of the page (SectionNav in DashboardShell). */}
      <nav className="min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-3 pt-4 pb-4" aria-label="Sections">
        <ul className="space-y-0.5">
          {groups.map((group) => {
            const active = group.items.some((item) => isActivePath(pathname, item.href));
            const Icon = group.icon;
            const badge = group.items.reduce((n, item) => n + (badges[item.href] ?? 0), 0);
            return (
              <li key={group.label} data-nav-section={group.label}>
                <Link
                  href={sectionHref(group)}
                  onClick={onClose}
                  aria-current={active ? "page" : undefined}
                  title={collapsed ? group.label : undefined}
                  className={cn("group relative flex h-10 min-w-0 items-center gap-3 rounded-lg px-3 text-[13px] transition-colors",
                    active ? "bg-brand-100/70 font-semibold text-slate-950" : "font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-950",
                    collapsed && "lg:justify-center lg:px-0")}
                >
                  {active && (
                    <span aria-hidden className={cn("absolute top-2 bottom-2 left-0 w-[3px] rounded-r-full bg-brand-600", collapsed && "lg:hidden")} />
                  )}
                  <Icon size={18} strokeWidth={active ? 2.2 : 1.8} aria-hidden
                    className={cn("shrink-0", active ? "text-slate-900" : "text-slate-400 group-hover:text-slate-700")} />
                  <span className={cn("min-w-0 truncate", collapsed && "lg:sr-only")}>{group.label}</span>
                  {badge > 0 && (
                    <span data-nav-badge aria-label={`${badge} new`}
                      className={cn("ml-auto flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-brand-600 px-1 text-[10px] leading-none font-semibold text-white",
                        collapsed && "lg:absolute lg:top-0.5 lg:right-0.5 lg:ml-0")}>
                      {badge > 99 ? "99+" : badge}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      {/* Desktop collapse control */}
      <div className="hidden shrink-0 border-t border-slate-200 p-3 lg:block">
        <button
          type="button"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-controls="app-sidebar"
          aria-expanded={!collapsed}
          className={cn(
            "flex h-10 w-full items-center gap-3 rounded-lg px-3",
            "text-[12px] font-semibold text-slate-500",
            "transition-colors hover:bg-slate-100 hover:text-slate-900",
            collapsed && "justify-center px-0",
          )}
        >
          {collapsed ? (
            <ChevronsRight size={18} aria-hidden />
          ) : (
            <ChevronsLeft size={18} aria-hidden />
          )}

          {!collapsed && <span>Collapse sidebar</span>}
        </button>
      </div>
    </aside>
  );
}
