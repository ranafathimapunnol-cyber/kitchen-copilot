import Badge, { type BadgeTone } from "@/components/ui/Badge";
import { VERIFICATION_LABELS, type VerificationStatus } from "@/lib/payments";

const TONES: Record<VerificationStatus, BadgeTone> = {
  DRAFT: "neutral",
  PENDING: "warning",
  VERIFIED: "success",
  REJECTED: "danger",
  NOT_REVIEWED: "neutral",
};

/** A bill's verification status, kept apart from its payment status. */
export default function VerificationBadge({ status }: { status?: VerificationStatus | null }) {
  const state = status ?? "NOT_REVIEWED";
  return (
    <Badge tone={TONES[state] ?? "neutral"} dot>
      {VERIFICATION_LABELS[state] ?? state}
    </Badge>
  );
}
