"use client";

import { Package } from "lucide-react";

import { apiUrl } from "@/lib/api/client";
import { SIMPLE_API } from "@/lib/simple";
import { cn } from "@/components/ui/cn";

type Props = { id?: number | null; emoji?: string | null; photo?: string | null; name: string; size?: "sm" | "md" | "lg" };

const SIZES = { sm: "h-8 w-8 text-base", md: "h-10 w-10 text-xl", lg: "h-16 w-16 text-3xl" };

/** An item's photo, else its emoji, else a neutral package icon. */
export default function ItemAvatar({ id, emoji, photo, name, size = "md" }: Props) {
  const box = cn("flex shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50", SIZES[size]);
  if (id && photo) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- authenticated API image, not a static asset
      <img src={apiUrl(`${SIMPLE_API}/items/${id}/photo?v=${encodeURIComponent(photo)}`)} alt="" className={cn(box, "object-cover")} />
    );
  }
  return (
    <span className={box} aria-hidden title={name}>
      {emoji ? <span className="leading-none">{emoji}</span> : <Package size={size === "lg" ? 26 : 16} className="text-slate-400" />}
    </span>
  );
}
