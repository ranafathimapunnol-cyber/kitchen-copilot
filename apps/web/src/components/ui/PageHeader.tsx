"use client";

import { createContext, useContext, type ElementType, type ReactNode } from "react";

type Props = {
  title: string;
  description?: ReactNode;
  /** Accepted for existing callers; the compact header no longer shows them. */
  eyebrow?: string;
  icon?: ElementType;
  /** Buttons, right-aligned on wide screens and wrapped below on narrow. */
  actions?: ReactNode;
  /** A line of chips or metadata under the description. */
  meta?: ReactNode;
};

/** Set by a workspace that shows screens as tabs: their headers become
 * section headings (h2, no module figures) under the workspace's own title. */
export const EmbeddedHeader = createContext(false);

export default function PageHeader({
  title,
  description,
  actions,
  meta,
}: Props) {
  const embedded = useContext(EmbeddedHeader);

  if (embedded) {
    return (
      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h2 className="text-lg leading-tight font-semibold tracking-tight text-slate-900">{title}</h2>
          {description && <p className="mt-1 max-w-2xl text-sm leading-relaxed text-slate-500">{description}</p>}
          {meta && <div className="mt-2 flex flex-wrap items-center gap-2">{meta}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2 sm:shrink-0 sm:justify-end">{actions}</div>}
      </header>
    );
  }

  // Compact header (5 Dec 2026): the top bar already names the page and its
  // section, so the title is modest, the section eyebrow and icon tile are
  // dropped, and the module figure strip no longer repeats under every title.
  return (
    <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between" data-page-header>
      <div className="min-w-0">
        <h1 className="text-xl leading-tight font-semibold tracking-tight text-slate-900 sm:text-[22px]">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-[13px] leading-relaxed text-slate-500">{description}</p>}
        {meta && <div className="mt-2 flex flex-wrap items-center gap-2">{meta}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 sm:shrink-0 sm:justify-end">{actions}</div>}
    </header>
  );
}
