"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

import { api, apiStream } from "@/lib/api/client";
import { canAccessPath } from "@/lib/auth/permissions";
import { AGENT_ENDPOINT } from "@/lib/api/endpoints";
import { pageContext, type AgentMessage, type AgentProposal, type AgentStatus } from "@/lib/agent";
import { errorMessage } from "@/lib/payments";
import Button from "@/components/ui/Button";
import { Field, TextArea } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

export type Conversation = { id: number; title: string; updated_at: string };
export type Thread = { id: number; title: string; messages: AgentMessage[]; proposals: AgentProposal[] };
type Reply = { conversation_id: number; title: string; question: AgentMessage; answer: AgentMessage; proposals: AgentProposal[] };

type CopilotState = {
  /** Campus users only; the API refuses everyone else. */
  available: boolean;
  status: AgentStatus | null;
  statusError: string;
  conversations: Conversation[];
  thread: Thread | null;
  sending: boolean;
  /** PENDING proposals this user may approve or reject. */
  awaiting: AgentProposal[];
  send: (text: string) => Promise<boolean>;
  newConversation: () => void;
  openConversation: (id: number) => Promise<void>;
  refreshAwaiting: () => void;
  requestDecision: (p: AgentProposal, approve: boolean) => void;
  /** Submit a draft for approval or cancel one's own request (with a confirmation). */
  requestAction: (p: AgentProposal, kind: "submit" | "cancel") => void;
  /** The answer arriving now (server-sent events): plan, tools checked and text so far. */
  live: LiveAnswer | null;
  /** Called after a decision so other views can refresh their lists. */
  onProposalChange: (listener: (p: AgentProposal) => void) => () => void;
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
};

export type LiveAnswer = { plan: string[]; tools: { name: string; ok: boolean }[]; text: string };
type Pending = { p: AgentProposal; kind: "approve" | "reject" | "submit" | "cancel" };
const CONFIRM: Record<Pending["kind"], { title: string; button: string; done: string }> = {
  approve: { title: "Approve this request?", button: "Approve", done: "" },
  reject: { title: "Reject this request?", button: "Reject", done: "Request rejected." },
  submit: { title: "Submit this request for approval?", button: "Submit for approval",
    done: "Submitted for approval. Nothing changes until it is approved." },
  cancel: { title: "Cancel this request?", button: "Cancel request", done: "Request cancelled." },
};

const CopilotContext = createContext<CopilotState | null>(null);

export function useCopilot(): CopilotState {
  const value = useContext(CopilotContext);
  if (!value) throw new Error("useCopilot must be used inside CopilotProvider");
  return value;
}

const POLL_MS = 120_000;

/**
 * One Copilot conversation for the whole dashboard. It lives in the shell,
 * so it carries across page changes; the open conversation id is kept for
 * the browser tab (sessionStorage) so a reload reopens it. Every figure and
 * every decision goes through /api/agent, which checks the user's role,
 * permissions and campus on each call.
 */
export default function CopilotProvider({ userId, role, permissions, children }: {
  userId: number | string; role: string; permissions: string[]; children: ReactNode;
}) {
  const toast = useToast();
  const pathname = usePathname();
  // STAFF need copilot.read (27 Nov 2026); the API checks the same.
  const available = canAccessPath(role, "/dashboard/copilot", permissions);
  const storageKey = `kc.copilot.thread.${userId}`;

  const [status, setStatus] = useState<AgentStatus | null>(null);
  const [statusError, setStatusError] = useState("");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [thread, setThread] = useState<Thread | null>(null);
  const [sending, setSending] = useState(false);
  const [awaiting, setAwaiting] = useState<AgentProposal[]>([]);
  const [panelOpen, setPanelOpen] = useState(false);
  const [decision, setDecision] = useState<Pending | null>(null);
  const [live, setLive] = useState<LiveAnswer | null>(null);
  const [note, setNote] = useState("");
  const [deciding, setDeciding] = useState(false);
  const listeners = useRef(new Set<(p: AgentProposal) => void>());
  const threadRef = useRef<Thread | null>(null);
  useEffect(() => { threadRef.current = thread; }, [thread]);

  const remember = useCallback((id: number | null) => {
    try {
      if (id) window.sessionStorage.setItem(storageKey, String(id));
      else window.sessionStorage.removeItem(storageKey);
    } catch { /* storage blocked: the conversation still lasts until reload */ }
  }, [storageKey]);

  const refreshAwaiting = useCallback(() => {
    api.get<{ items: AgentProposal[] }>(`${AGENT_ENDPOINT}/proposals?status=PENDING`)
      .then((r) => setAwaiting(r.items.filter((p) => p.can_decide)))
      .catch(() => undefined);
  }, []);

  // Status, recent conversations and the conversation open in this tab.
  useEffect(() => {
    if (!available) return;
    let active = true;
    api.get<AgentStatus>(`${AGENT_ENDPOINT}/status`)
      .then((s) => {
        if (!active) return;
        setStatus(s);
        if (!s.enabled) return;
        api.get<{ items: Conversation[] }>(`${AGENT_ENDPOINT}/conversations`)
          .then((r) => active && setConversations(r.items)).catch(() => undefined);
        let saved: string | null = null;
        try { saved = window.sessionStorage.getItem(storageKey); } catch { /* blocked */ }
        if (saved && /^\d+$/.test(saved)) {
          api.get<Thread>(`${AGENT_ENDPOINT}/conversations/${saved}`)
            .then((t) => active && setThread(t))
            .catch(() => remember(null));
        }
      })
      .catch((err: unknown) => active && setStatusError(errorMessage(err, "Unable to reach Kitchen Copilot.")));
    return () => { active = false; };
  }, [available, storageKey, remember]);

  // Approvals waiting for this user: on start, every two minutes while the
  // tab is visible, and when the tab becomes visible again.
  useEffect(() => {
    // Requests can be decided even while the assistant is off (4 Dec 2026).
    if (!available) return;
    refreshAwaiting();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") refreshAwaiting(); }, POLL_MS);
    const onVisible = () => { if (document.visibilityState === "visible") refreshAwaiting(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [available, refreshAwaiting]);

  const send = useCallback(async (message: string): Promise<boolean> => {
    const body = message.trim();
    if (body.length < 2 || sending) return false;
    setSending(true);
    const current = threadRef.current;
    const pending: AgentMessage = { id: -1, role: "user", content: body, payload: {}, created_at: new Date().toISOString() };
    setThread((t) => t ? { ...t, messages: [...t.messages, pending] } : { id: 0, title: body, messages: [pending], proposals: [] });
    const request = { text: body, conversation_id: current?.id || null, page: pageContext(pathname) };
    try {
      let r: Reply | null = null;
      setLive({ plan: [], tools: [], text: "" });
      try {
        await apiStream(`${AGENT_ENDPOINT}/messages/stream`, request, (event, data) => {
          const d = data as Record<string, unknown>;
          if (event === "plan") setLive((l) => l && { ...l, plan: (d.plan as string[]) ?? [] });
          else if (event === "tool") setLive((l) => l && { ...l, tools: [...l.tools, { name: String(d.name), ok: Boolean(d.ok) }] });
          else if (event === "delta") setLive((l) => l && { ...l, text: l.text + String(d.text ?? "") });
          else if (event === "done") r = data as Reply;
        });
      } catch (err) {
        // An expired session: the ordinary request refreshes it and retries.
        if ((err as { status?: number }).status !== 401) throw err;
        r = await api.post<Reply>(`${AGENT_ENDPOINT}/messages`, request);
      }
      if (!r) throw new Error("The answer was interrupted. Nothing was changed; please ask again.");
      const done: Reply = r;
      setThread((t) => ({
        id: done.conversation_id, title: done.title,
        messages: [...(t?.messages ?? []).filter((m) => m.id !== -1), done.question, done.answer],
        proposals: [...(t?.proposals ?? []).filter((x) => !done.proposals.some((n) => n.id === x.id)), ...done.proposals],
      }));
      remember(done.conversation_id);
      setConversations((list) => [{ id: done.conversation_id, title: done.title, updated_at: done.answer.created_at },
        ...list.filter((c) => c.id !== done.conversation_id)]);
      if (done.proposals.length) refreshAwaiting();
      return true;
    } catch (err) {
      setThread((t) => {
        if (!t) return null;
        const messages = t.messages.filter((m) => m.id !== -1);
        return t.id || messages.length ? { ...t, messages } : null;
      });
      toast.error(errorMessage(err, "Kitchen Copilot could not answer."));
      return false;
    } finally {
      setSending(false);
      setLive(null);
    }
  }, [sending, pathname, remember, refreshAwaiting, toast]);

  const newConversation = useCallback(() => { setThread(null); remember(null); }, [remember]);

  const openConversation = useCallback(async (id: number) => {
    try {
      setThread(await api.get<Thread>(`${AGENT_ENDPOINT}/conversations/${id}`));
      remember(id);
    } catch (err) {
      toast.error(errorMessage(err, "Unable to open the conversation."));
    }
  }, [remember, toast]);

  const requestDecision = useCallback((p: AgentProposal, approve: boolean) => { setNote(""); setDecision({ p, kind: approve ? "approve" : "reject" }); }, []);
  const requestAction = useCallback((p: AgentProposal, kind: "submit" | "cancel") => { setNote(""); setDecision({ p, kind }); }, []);

  const onProposalChange = useCallback((listener: (p: AgentProposal) => void) => {
    listeners.current.add(listener);
    return () => { listeners.current.delete(listener); };
  }, []);

  async function decide() {
    if (!decision || deciding) return;                 // no double decision
    setDeciding(true);
    try {
      const updated = await api.post<AgentProposal>(`${AGENT_ENDPOINT}/proposals/${decision.p.id}/${decision.kind}`,
        decision.kind === "reject" ? { reason: note.trim() } : decision.kind === "submit" ? undefined : { note: note.trim() || null });
      setThread((t) => t ? { ...t, proposals: t.proposals.map((x) => x.id === updated.id ? updated : x) } : t);
      setAwaiting((list) => list.filter((x) => x.id !== updated.id));
      listeners.current.forEach((fn) => fn(updated));
      if (updated.status === "EXECUTED") {
        toast.success(updated.action_type === "RECORD_STOCK_RECEIPT"
          ? `Recorded. ${updated.result.item} stock is now ${updated.result.new_stock} ${updated.result.unit ?? ""}.`
          : `Created ${updated.result.number ?? ""}. It stays a draft until you finish it on its screen.`);
      } else if (updated.status === "FAILED") toast.error(`Not carried out: ${updated.error}`);
      else toast.success(CONFIRM[decision.kind].done);
      setDecision(null);
    } catch (err) {
      toast.error(errorMessage(err, "The decision could not be saved."));
      // Expired, already decided or no longer allowed: show the current state
      // instead of a stale card with live buttons.
      setDecision(null);
      refreshAwaiting();
      const openId = thread?.id;
      if (openId) {
        api.get<Thread>(`${AGENT_ENDPOINT}/conversations/${openId}`)
          .then((fresh) => setThread((t) => (t && t.id === fresh.id ? fresh : t)))
          .catch(() => undefined);
      }
    } finally {
      setDeciding(false);
    }
  }

  const value = useMemo<CopilotState>(() => ({
    available, status, statusError, conversations, thread, sending, awaiting,
    send, newConversation, openConversation, refreshAwaiting, requestDecision, requestAction, live, onProposalChange,
    panelOpen, setPanelOpen,
  }), [available, status, statusError, conversations, thread, sending, awaiting, send, newConversation,
    openConversation, refreshAwaiting, requestDecision, requestAction, live, onProposalChange, panelOpen]);

  return (
    <CopilotContext.Provider value={value}>
      {children}
      <Modal open={decision !== null} onClose={() => !deciding && setDecision(null)} size="sm" dismissible={!deciding}
        title={decision ? CONFIRM[decision.kind].title : ""}
        description={decision?.p.title}
        footer={<>
          <Button variant="secondary" onClick={() => setDecision(null)} disabled={deciding}>Back</Button>
          <Button variant={decision?.kind === "reject" || decision?.kind === "cancel" ? "danger" : "primary"} loading={deciding}
            disabled={decision?.kind === "reject" && note.trim().length < 3} onClick={decide} data-confirm={decision?.kind}>
            {decision ? CONFIRM[decision.kind].button : ""}
          </Button>
        </>}>
        <div className="space-y-3 text-sm">
          {decision?.kind === "approve" && (
            <p className="text-slate-600">{decision.p.action_type === "RECORD_STOCK_RECEIPT"
              ? "Your permission, the item, the supplier and the reference are checked again now. On approval the supplier bill and goods receipt are recorded and the stock rises, in one transaction, under your name in the audit log."
              : "Your permission is checked again now. The record is created through the normal application rules and recorded in the audit log under your name. It is saved as a draft or request; nothing is posted to stock or sent to a supplier."}</p>
          )}
          {decision?.kind === "submit" && (
            <p className="text-slate-600">The request becomes pending. Anyone allowed to record it may approve it, you included if you have that right; the others who may approve it are notified. Nothing changes in stock, bills or orders until it is approved.</p>
          )}
          {decision?.kind !== "submit" && (
            <Field label={decision?.kind === "reject" ? "Reason" : "Note (optional)"} required={decision?.kind === "reject"}>
              {({ id }) => <TextArea id={id} rows={3} value={note} onChange={(e) => setNote(e.target.value)} data-autofocus />}
            </Field>
          )}
        </div>
      </Modal>
    </CopilotContext.Provider>
  );
}
