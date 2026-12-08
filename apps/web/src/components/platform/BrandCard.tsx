"use client";

import { useState } from "react";
import type { ReactNode } from "react";
import Link from "next/link";

import { apiUrl } from "@/lib/api/client";
import { ownerMediaPath, type CampusMedia, type MediaOwner } from "@/lib/platform";
import { cn } from "@/components/ui/cn";
import { ActiveBadge } from "./parts";

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";

/** An authenticated image that falls back quietly when missing. */
function Picture({ src, alt, className }: { src: string | null; alt: string; className: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) return null;
  // eslint-disable-next-line @next/next/no-img-element -- authenticated API image
  return <img src={src} alt={alt} onError={() => setFailed(true)} className={className} />;
}

/** A cover photo with the logo over it: used by organisation and campus
 * cards and headers. Without images it shows a quiet brand-tinted band and
 * the initials. */
export function BrandBanner({ owner, id, name, media, size = "card" }: {
  owner: MediaOwner; id: number; name: string; media?: CampusMedia; size?: "card" | "hero";
}) {
  const cover = media?.photo ? apiUrl(ownerMediaPath(owner, id, "photo", media.photo)) : null;
  const logo = media?.logo ? apiUrl(ownerMediaPath(owner, id, "logo", media.logo)) : null;
  const hero = size === "hero";
  return (
    <div className={cn("relative", hero ? "h-40 sm:h-52" : "h-28")}>
      <div className={cn("absolute inset-0 overflow-hidden bg-gradient-to-br from-[#202522] via-[#2b322d] to-[#3c4a2a]", hero ? "rounded-2xl" : "")}>
        <Picture src={cover} alt="" className="h-full w-full object-cover" />
      </div>
      <span className={cn("absolute flex items-center justify-center overflow-hidden border-4 border-white bg-white shadow-sm",
        hero ? "-bottom-8 left-5 h-20 w-20 rounded-2xl sm:left-6" : "-bottom-7 left-4 h-14 w-14 rounded-xl")}>
        <Picture src={logo} alt={`${name} logo`} className="h-full w-full object-contain p-1" />
        {!logo && <span className={cn("font-semibold text-slate-500", hero ? "text-xl" : "text-base")} aria-hidden>{initials(name)}</span>}
      </span>
    </div>
  );
}

/** A branded card: banner, name, code, status, then any facts. */
export default function BrandCard({ owner, id, name, code, active, media, href, facts, footer, ...rest }: {
  owner: MediaOwner; id: number; name: string; code: string; active: boolean; media?: CampusMedia; href: string;
  facts?: ReactNode; footer?: ReactNode; [key: `data-${string}`]: string | undefined;
}) {
  return (
    <li {...rest} className="group flex flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-xs transition-shadow hover:shadow-card">
      <Link href={href} className="flex flex-1 flex-col focus-visible:outline-2 focus-visible:-outline-offset-2" aria-label={`Open ${name}`}>
        <BrandBanner owner={owner} id={id} name={name} media={media} />
        <div className="flex flex-1 flex-col px-4 pt-9 pb-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="truncate text-[15px] font-semibold tracking-tight text-slate-900 group-hover:underline" title={name}>{name}</h2>
              <p className="mt-0.5 font-mono text-xs tracking-wide text-slate-500">{code}</p>
            </div>
            <ActiveBadge active={active} />
          </div>
          {facts && <div className="mt-4">{facts}</div>}
        </div>
      </Link>
      {footer && <div className="border-t border-slate-100 bg-slate-50/60 px-4 py-2.5">{footer}</div>}
    </li>
  );
}

export function CardFacts({ items }: { items: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="grid grid-cols-2 gap-3">
      {items.map((f) => (
        <div key={f.label} className="min-w-0 rounded-xl bg-slate-50 px-3 py-2">
          <dt className="text-[11px] text-slate-500">{f.label}</dt>
          <dd className="mt-0.5 truncate text-sm font-semibold text-slate-900 tabular-nums">{f.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function CardSkeletons({ label }: { label: string }) {
  return (
    <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-busy="true" aria-label={label}>
      {[0, 1, 2].map((i) => (
        <li key={i} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
          <span className="block h-28 animate-pulse bg-slate-100" />
          <span className="block space-y-2 px-4 pt-9 pb-4"><span className="block h-4 w-2/3 animate-pulse rounded bg-slate-100" /><span className="block h-3 w-1/3 animate-pulse rounded bg-slate-100" /></span>
        </li>
      ))}
    </ul>
  );
}
