"use client";

import { useMemo, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

import { formatDateTime } from "@/lib/payments";
import { inviteLink, type OrgInvite } from "@/lib/platform";
import Alert from "@/components/ui/Alert";
import Button from "@/components/ui/Button";
import Modal from "@/components/ui/Modal";

/** Shows an Organisation Admin's setup link once, to copy and hand over
 * privately. It is not stored anywhere in the app and works once. */
export default function InviteLinkDialog({ invite, onClose }: { invite: OrgInvite | null; onClose: () => void }) {
  const field = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  const link = useMemo(() => (invite && typeof window !== "undefined" ? inviteLink(invite, window.location.origin) : null), [invite]);
  if (!invite) return null;

  async function copy() {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      field.current?.select();             // the person copies it themselves
    }
  }

  return (
    <Modal open onClose={onClose} size="md" title={`Invitation for ${invite.admin.full_name}`}
      description={invite.delivery === "email"
        ? `A setup link was emailed to ${invite.admin.email}.`
        : `Send this link to ${invite.admin.email} privately. They choose their own password; the link works once.`}
      footer={<Button onClick={onClose}>Done</Button>}>
      {invite.delivery === "link" && (
        link ? (
          <div className="space-y-3" data-invite-link>
            <div className="flex gap-2">
              <input ref={field} readOnly value={link} aria-label="Setup link" onFocus={(e) => e.currentTarget.select()}
                className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-700" />
              <Button variant="secondary" icon={copied ? <Check size={15} /> : <Copy size={15} />} onClick={() => void copy()}>
                {copied ? "Copied" : "Copy link"}
              </Button>
            </div>
            <p className="text-xs text-slate-500">Expires {formatDateTime(invite.expires_at)}. Issuing a new link makes this one stop working.</p>
            <Alert tone="warning">This link is shown only now. Anyone with it can set this account&rsquo;s password until it is used or expires.</Alert>
          </div>
        ) : <Alert tone="error">The link could not be built. Issue a new one.</Alert>
      )}
    </Modal>
  );
}
