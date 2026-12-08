"""Kitchen Copilot API (Stage 12).

Off unless AGENT_ENABLED is true (the status endpoint always answers, so
the screen can say the assistant is turned off). Campus users only; each
user sees their own conversations. Proposals are visible to everyone in
the campus who may decide them, and to their author.

4 Dec 2026: operational tools and approval requests (app/agent/planner.py,
answers.py, requests.py); POST /api/agent/messages/stream answers as
server-sent events; the approval endpoints (list, submit, approve, reject,
cancel, history) work for campus users even while the assistant is off, so
waiting requests can always be decided.
"""

import json

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, text as sql_text
from sqlalchemy.orm import Session

from app.agent import engine, executor, knowledge, planner
from app.agent import tools as T
from app.agent.intent import llm_available
from app.api.dependencies import get_current_user
from app.api.routes.master_data import record_audit
from app.core.clock import utc_iso
from app.core.config import settings
from app.db.session import get_db
from app.models.agent import AgentConversation, AgentMessage, AgentProposal, AgentStep
from app.models.audit_log import AuditLog
from app.models.user import User, UserRole

router = APIRouter(prefix="/api/agent", tags=["Kitchen Copilot"])
MESSAGES_PER_10_MIN = 30
# Namespace of the per-user advisory lock that serialises one person's
# messages (pg_advisory_xact_lock(namespace, user id)).
RATE_LOCK_NAMESPACE = 12_001


def serialise_user_turns(db: Session, user: User) -> None:
    """One message at a time per person, so concurrent requests cannot all
    pass the rate-limit count before any of them is saved. A transaction-level
    advisory lock: released at commit or rollback, touches no table and does
    not block sign-in or other users. PostgreSQL only (SQLite serialises
    writers anyway)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(sql_text("SELECT pg_advisory_xact_lock(:namespace, :user_id)"),
                   {"namespace": RATE_LOCK_NAMESPACE, "user_id": user.id})
# Meal planning ("plan_procure") was removed on 4 Dec 2026.
WORKFLOW_TOOLS = {"explain_spending": "spending_comparison",
                  "stock_difference": "latest_count_line", "attention": "operations_overview"}


def campus_user(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
    if user.role == UserRole.SUPER_ADMIN or user.campus_id is None:
        raise HTTPException(status_code=403, detail="Kitchen Copilot is for campus users.")
    # Owner request 27 Nov 2026: STAFF use Copilot only when an Admin has
    # assigned copilot.read; ADMIN and KITCHEN_MANAGER always may.
    from app.api.dependencies import user_has_permission

    if not user_has_permission(db, user, "copilot.read"):
        raise HTTPException(status_code=403, detail="Kitchen Copilot has not been assigned to you.")
    return user


def enabled_user(user: User = Depends(campus_user)) -> User:
    if not settings.AGENT_ENABLED:
        raise HTTPException(status_code=503, detail="Kitchen Copilot is turned off (AGENT_ENABLED=false).")
    return user


class MessageInput(BaseModel):
    text: str = Field(min_length=2, max_length=1000)
    conversation_id: int | None = Field(default=None, gt=0)
    # The screen the person is viewing; focuses answers, grants nothing.
    page: str | None = Field(default=None, max_length=120, pattern=r"^/dashboard(/[a-z0-9-]+){0,4}$")


class Decision(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class Rejection(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict(db.query(User.id, User.full_name).filter(User.id.in_(ids or {0})))


def proposal_out(db: Session, user: User, p: AgentProposal, people: dict | None = None) -> dict:
    people = people or names(db, [p.created_by, p.decided_by])
    status = "EXPIRED" if p.status == "PENDING" and executor.expired(p) else p.status
    return {"id": p.id, "conversation_id": p.conversation_id, "workflow": p.workflow, "action_type": p.action_type,
            "title": p.title, "rationale": p.rationale, "payload": p.payload, "status": status,
            "required_permission": p.required_permission, "created_at": utc_iso(p.created_at),
            "created_by_name": people.get(p.created_by), "decided_by_name": people.get(p.decided_by),
            "decided_at": utc_iso(p.decided_at) if p.decided_at else None, "decision_note": p.decision_note,
            "result": p.result or {}, "error": p.error, "created_by": p.created_by, "mine": p.created_by == user.id,
            "can_decide": status == "PENDING" and executor.can_decide(db, user, p),
            "can_submit": status == "DRAFT" and p.created_by == user.id,
            "can_cancel": status in ("DRAFT", "PENDING") and p.created_by == user.id}


def message_out(m: AgentMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "payload": m.payload or {}, "created_at": utc_iso(m.created_at)}


def own_conversation(db: Session, user: User, conversation_id: int) -> AgentConversation:
    c = db.query(AgentConversation).filter(AgentConversation.id == conversation_id,
                                           AgentConversation.campus_id == user.campus_id,
                                           AgentConversation.user_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return c


@router.get("/status")
def agent_status(db: Session = Depends(get_db), user: User = Depends(campus_user)):
    return {
        "enabled": settings.AGENT_ENABLED,
        "reader": "gemini" if llm_available() else "rules",
        "external_model": settings.GEMINI_MODEL if llm_available() else None,
        "procedures_loaded": len(knowledge.documents()),
        "workflows": {w: T.allowed(db, user, tool) for w, tool in WORKFLOW_TOOLS.items()},
        "proposal_ttl_hours": settings.AGENT_PROPOSAL_TTL_HOURS,
        # 4 Dec 2026: Gemini only plans (names in, no figures out); its key is
        # checked once and the result kept, never sent to the browser.
        "llm": planner.llm_health() if settings.AGENT_ENABLED else {"state": "off"},
        "data_policy": "Only your wording and item, supplier and meal-session names are sent to the AI model; "
                       "figures are read from your records by the server.",
    }


@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db), user: User = Depends(enabled_user)):
    rows = (db.query(AgentConversation).filter(AgentConversation.campus_id == user.campus_id,
                                               AgentConversation.user_id == user.id)
            .order_by(AgentConversation.updated_at.desc()).limit(50).all())
    return {"items": [{"id": c.id, "title": c.title, "updated_at": utc_iso(c.updated_at)} for c in rows]}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: User = Depends(enabled_user)):
    c = own_conversation(db, user, conversation_id)
    messages = db.query(AgentMessage).filter(AgentMessage.conversation_id == c.id).order_by(AgentMessage.id).all()
    proposals = db.query(AgentProposal).filter(AgentProposal.conversation_id == c.id).order_by(AgentProposal.id).all()
    people = names(db, [p.created_by for p in proposals] + [p.decided_by for p in proposals])
    return {"id": c.id, "title": c.title, "messages": [message_out(m) for m in messages],
            "proposals": [proposal_out(db, user, p, people) for p in proposals]}


@router.get("/conversations/{conversation_id}/trace")
def conversation_trace(conversation_id: int, db: Session = Depends(get_db), user: User = Depends(enabled_user)):
    c = own_conversation(db, user, conversation_id)
    steps = db.query(AgentStep).filter(AgentStep.conversation_id == c.id).order_by(AgentStep.id).all()
    return {"items": [{"id": s.id, "message_id": s.message_id, "seq": s.seq, "kind": s.kind, "name": s.name,
                       "input": s.input, "output": s.output, "ok": s.ok, "duration_ms": s.duration_ms,
                       "created_at": utc_iso(s.created_at)} for s in steps]}


@router.post("/messages")
def send_message(payload: MessageInput, db: Session = Depends(get_db), user: User = Depends(enabled_user)):
    return handle_message(payload, db, user)[0]


@router.post("/messages/stream")
def stream_message(payload: MessageInput, db: Session = Depends(get_db), user: User = Depends(enabled_user)):
    """The same turn as POST /messages, answered as server-sent events:
    `plan` (the steps), one `tool` per tool call, `delta` text chunks and a
    final `done` with the saved message (or `error`). Rate limits and
    validation errors are ordinary HTTP errors before the stream starts."""
    result, steps = handle_message(payload, db, user)

    def events():
        def event(name: str, data) -> str:
            return f"event: {name}\ndata: {json.dumps(data, default=str)}\n\n"
        answer = result["answer"]
        yield event("plan", {"plan": answer["payload"].get("plan", []), "conversation_id": result["conversation_id"]})
        for s in steps:
            yield event("tool", s)
        words = answer["content"].split(" ")
        for i in range(0, len(words), 6):
            yield event("delta", {"text": " ".join(words[i:i + 6]) + (" " if i + 6 < len(words) else "")})
        yield event("done", result)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def previous_turn(db: Session, last: AgentMessage | None) -> dict | None:
    """The answer a follow-up ("Are you sure?", "Tell me more") is about: the
    previous answer of this conversation, skipping earlier follow-up replies
    that read no records, so "Are you sure?" then "How did you do that?" both
    refer to the same answer. Gives its category, tool and arguments,
    workflow, steps, tool results (name and ok only), text, and the question
    it answered. Read from the conversation already checked by
    own_conversation, so it never crosses users or campuses."""
    from app.agent import conversation as conv

    if last is None:
        return None
    rows = (db.query(AgentMessage).filter(AgentMessage.conversation_id == last.conversation_id,
                                          AgentMessage.id <= last.id)
            .order_by(AgentMessage.id.desc()).limit(12).all())
    pairs = [(rows[i], rows[i + 1].content if i + 1 < len(rows) and rows[i + 1].role == "user" else None)
             for i in range(len(rows)) if rows[i].role == "assistant"]
    answer, asked = pairs[0]
    for candidate, question in pairs:
        answer, asked = candidate, question
        about_previous = question is not None and conv.small_talk(question) in conv.FOLLOW_UPS
        if not (about_previous and not (candidate.payload or {}).get("tools")):
            break
    payload = answer.payload or {}
    intent = payload.get("intent") or {}
    return {"category": intent.get("category"), "tool": intent.get("tool"), "args": intent.get("args") or {},
            "workflow": payload.get("workflow"), "status": payload.get("status"), "plan": payload.get("plan") or [],
            "tools": [{"name": t.get("name"), "ok": t.get("ok")} for t in payload.get("tools") or []],
            "text": answer.content, "asked": asked}


def handle_message(payload: MessageInput, db: Session, user: User) -> tuple[dict, list[dict]]:
    text = " ".join(payload.text.split())
    serialise_user_turns(db, user)
    since = datetime.now(timezone.utc) - timedelta(minutes=10)
    recent = (db.query(func.count(AgentMessage.id)).join(AgentConversation, AgentConversation.id == AgentMessage.conversation_id)
              .filter(AgentConversation.user_id == user.id, AgentMessage.role == "user", AgentMessage.created_at >= since)
              .scalar())
    if recent >= MESSAGES_PER_10_MIN:
        raise HTTPException(status_code=429, detail="Too many messages. Wait a few minutes and try again.")
    if payload.conversation_id:
        conversation = own_conversation(db, user, payload.conversation_id)
    else:
        conversation = AgentConversation(campus_id=user.campus_id, user_id=user.id, title=text[:120])
        db.add(conversation)
        db.flush()
    last = (db.query(AgentMessage).filter(AgentMessage.conversation_id == conversation.id, AgentMessage.role == "assistant")
            .order_by(AgentMessage.id.desc()).first())
    # The previous answer's intent, only when it asked a question, and that
    # question (so it is not asked twice). Conversations belong to one user
    # and campus (own_conversation), so state never crosses either.
    earlier = None
    if last and (last.payload or {}).get("status") == "needs_info" and (last.payload or {}).get("intent"):
        earlier = {**last.payload["intent"], "question": last.content}
    previous = previous_turn(db, last)
    question = AgentMessage(conversation_id=conversation.id, campus_id=user.campus_id, role="user", content=text, payload={})
    db.add(question)
    db.flush()
    reply, trace = engine.run_turn(db, user, conversation.id, text, earlier, payload.page, previous)
    # The tool calls of this turn, for the "checked …" status line.
    tools = [{"name": s.name, "ok": s.ok, "ms": s.duration_ms} for s in trace.steps if s.kind == "tool"]
    answer = AgentMessage(conversation_id=conversation.id, campus_id=user.campus_id, role="assistant",
                          content="\n\n".join(reply.text), payload={**reply.payload(), "tools": tools})
    db.add(answer)
    db.flush()
    for step in trace.steps:
        step.message_id = answer.id
    for p in reply.proposals:
        p.message_id = answer.id
    conversation.updated_at = datetime.now(timezone.utc)
    record_audit(db, user, "ASK", "AGENT_CONVERSATION", conversation.id, {
        "message_id": answer.id, "workflow": reply.intent.workflow, "page": payload.page, "status": reply.status,
        "reader": reply.intent.reader, "tools": [s.name for s in trace.steps if s.kind == "tool"],
        "proposals": [p.id for p in reply.proposals]})
    db.commit()
    people = names(db, [user.id])
    return ({"conversation_id": conversation.id, "title": conversation.title, "question": message_out(question),
             "answer": message_out(answer), "proposals": [proposal_out(db, user, p, people) for p in reply.proposals]},
            [{"name": s.name, "kind": s.kind, "ok": s.ok, "ms": s.duration_ms} for s in trace.steps if s.kind in ("tool", "llm")])


STATUSES = "^(DRAFT|PENDING|APPROVED|EXECUTED|FAILED|REJECTED|CANCELLED|EXPIRED)$"


@router.get("/proposals")
def list_proposals(status: str | None = Query(default=None, pattern=STATUSES),
                   db: Session = Depends(get_db), user: User = Depends(campus_user)):
    rows = (db.query(AgentProposal).filter(AgentProposal.campus_id == user.campus_id)
            .order_by(AgentProposal.id.desc()).limit(200).all())
    visible = [p for p in rows if p.created_by == user.id or executor.can_decide(db, user, p) or user.role == UserRole.ADMIN]
    people = names(db, [p.created_by for p in visible] + [p.decided_by for p in visible])
    items = [proposal_out(db, user, p, people) for p in visible]
    if status:
        items = [i for i in items if i["status"] == status]
    return {"items": items}


@router.post("/proposals/{proposal_id}/approve")
def approve_proposal(proposal_id: int, payload: Decision | None = None, db: Session = Depends(get_db),
                     user: User = Depends(campus_user)):
    p = executor.approve(db, user, proposal_id, (payload.note.strip() or None) if payload and payload.note else None)
    return proposal_out(db, user, p)


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: int, payload: Rejection, db: Session = Depends(get_db),
                    user: User = Depends(campus_user)):
    p = executor.reject(db, user, proposal_id, payload.reason.strip())
    return proposal_out(db, user, p)


@router.post("/proposals/{proposal_id}/submit")
def submit_proposal(proposal_id: int, db: Session = Depends(get_db), user: User = Depends(campus_user)):
    """The requester sends a DRAFT for approval (approvers are notified)."""
    return proposal_out(db, user, executor.submit(db, user, proposal_id))


@router.post("/proposals/{proposal_id}/cancel")
def cancel_proposal(proposal_id: int, payload: Decision | None = None, db: Session = Depends(get_db),
                    user: User = Depends(campus_user)):
    reason = (payload.note.strip() or None) if payload and payload.note else None
    return proposal_out(db, user, executor.cancel(db, user, proposal_id, reason))


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: int, db: Session = Depends(get_db), user: User = Depends(campus_user)):
    """One request with its audit history (requested, submitted, decided, executed)."""
    p = db.query(AgentProposal).filter(AgentProposal.id == proposal_id, AgentProposal.campus_id == user.campus_id).first()
    if not p or not (p.created_by == user.id or executor.can_decide(db, user, p)
                     or (user.role == UserRole.ADMIN)):
        raise HTTPException(status_code=404, detail="Request not found")
    rows = (db.query(AuditLog).filter(AuditLog.campus_id == user.campus_id, AuditLog.entity_type == "AGENT_PROPOSAL",
                                      AuditLog.entity_id == p.id).order_by(AuditLog.id).all())
    people = names(db, [r.user_id for r in rows] + [p.created_by, p.decided_by])
    history = [{"id": r.id, "action": r.action, "user_name": people.get(r.user_id) or "System",
                "at": utc_iso(r.created_at), "details": r.details} for r in rows]
    return {**proposal_out(db, user, p, people), "history": [{"id": 0, "action": "REQUESTED",
            "user_name": people.get(p.created_by), "at": utc_iso(p.created_at), "details": {}}] + history}
