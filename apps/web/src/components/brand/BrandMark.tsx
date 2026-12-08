import { cn } from "@/components/ui/cn";

/** The Kitchen Copilot mark (7 Dec 2026): a chef's hat with an AI spark, the
 * same drawing as the favicon (app/icon.svg). Decorative; pair it with the
 * product name. */
export default function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={cn("h-10 w-10 shrink-0", className)}>
      <rect width="32" height="32" rx="8" fill="#202522" />
      <g fill="#D9F18D">
        <circle cx="10.6" cy="13.2" r="4.6" /><circle cx="16" cy="10.6" r="5.6" /><circle cx="21.4" cy="13.2" r="4.6" />
        <rect x="9" y="13" width="14" height="7.2" /><rect x="9" y="21.4" width="14" height="3.6" rx="1.2" />
      </g>
      <path d="M16 12.4 L17.05 15.15 L19.8 16.2 L17.05 17.25 L16 20 L14.95 17.25 L12.2 16.2 L14.95 15.15 Z" fill="#202522" />
    </svg>
  );
}
