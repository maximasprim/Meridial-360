"""The running chat with the advisor: one private thread per person, with the recent conversation kept as the advisor's memory.

How it fits with the rest of the Advisor:
  * A message goes through exactly the path /advisor/ask uses (consent, daily and monthly caps, read-only tools bound to the
    person's own permissions, the same system rules) - the only difference is that the recent conversation is shown to the model.
  * The answer is also logged in `ai_recommendations` as an "ask", so the History tab and its review controls keep working.
  * A question and its answer are saved together and only once the answer exists, so a failed attempt leaves nothing behind
    and the memory never contains a question without a reply.

Memory is a sliding window: the newest messages that fit a size budget. Older messages stay on screen and in the database,
they just are not re-sent. Each reply is told the earlier figures may be out of date, so it looks them up again.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.advisor import schemas, tools
from app.modules.advisor.models import AIChatMessage
from app.modules.advisor.providers import AIError, Turn

MAX_MEMORY_MESSAGES = 20          # at most this many recent messages are shown to the model (10 question-and-answer pairs)
MAX_MEMORY_CHARS = 12_000         # ...and at most this much text in total, dropping the oldest first
MAX_MESSAGE_CHARS = 2_000         # a very long earlier message is cut to this when it is replayed
MAX_KEPT_MESSAGES = 500           # per person; older ones are deleted when new ones are saved

_PROMPT = ("Answer the farmer's question using the tools to look at the farm's data. If the data needed is not available to you, say so plainly. "
           "Keep it short; use a short list or table only if it helps.")
_MEMORY_NOTE = (" The earlier messages in this conversation are only context for what was asked and answered: any figures in them may be out of date, "
                "so look up again anything that matters.")


def _out(m: AIChatMessage) -> schemas.ChatMessageOut:
    return schemas.ChatMessageOut(id=m.id, seq=m.seq, role=m.role, text=m.content, tools_used=list(m.tools_used or []), created_at=m.created_at)


async def history(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, limit: int = 30, before: int | None = None) -> schemas.ChatPageOut:
    """A page of this person's conversation, oldest first. `before` is the seq of the oldest message already shown."""
    q = select(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id)
    if before is not None:
        q = q.where(AIChatMessage.seq < before)
    rows = (await db.execute(q.order_by(desc(AIChatMessage.seq)).limit(limit + 1))).scalars().all()
    return schemas.ChatPageOut(messages=[_out(m) for m in reversed(rows[:limit])], has_more=len(rows) > limit)


async def memory_turns(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> list[Turn]:
    """What the advisor is shown of the conversation so far: the newest messages that fit the budget, starting on the person's turn."""
    rows = (await db.execute(select(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id)
                             .order_by(desc(AIChatMessage.seq)).limit(MAX_MEMORY_MESSAGES))).scalars().all()
    kept: list[tuple[str, str]] = []
    total = 0
    for m in rows:                                                     # newest first, so the budget is spent on the most recent
        text = m.content if len(m.content) <= MAX_MESSAGE_CHARS else m.content[:MAX_MESSAGE_CHARS] + "…"
        if not text.strip() or total + len(text) > MAX_MEMORY_CHARS:
            break
        kept.append((m.role, text))
        total += len(text)
    kept.reverse()
    while kept and kept[0][0] != "user":                               # the model needs the conversation to open with the person's turn
        kept.pop(0)
    return [Turn("user" if role == "user" else "model", text=text) for role, text in kept]


async def send(db: AsyncSession, ctx: tools.Ctx, text: str) -> schemas.ChatSendOut:
    from app.modules.advisor import service           # the shared guarded path (also keeps this module free of an import cycle)
    provider = await service.ensure_ai_allowed(db, ctx.org_id)
    memory = await memory_turns(db, ctx.org_id, ctx.user_id)
    prompt = _PROMPT + (_MEMORY_NOTE if memory else "") + "\n\nQUESTION: " + text
    try:
        res, _ = await service.run_agent(db, ctx, provider, prompt, history=memory)
    except AIError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, exc.user_message)
    answer = (res.text or "").strip()
    if not answer:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The assistant did not give an answer. Please try again.")
    used = list(dict.fromkeys(res.tools_used))
    rec = await service._store(db, ctx, "ask", "ai", text[:200], answer[:500], {"answer": answer},
                               {"question": text, "tools_used": res.tools_used, "via": "chat"}, res, provider)
    now = datetime.now(timezone.utc)
    question = AIChatMessage(organization_id=ctx.org_id, user_id=ctx.user_id, role="user", content=text, created_at=now)
    db.add(question)
    await db.flush()                                                   # saved one at a time so seq follows the order they happened in
    reply = AIChatMessage(organization_id=ctx.org_id, user_id=ctx.user_id, role="assistant", content=answer, tools_used=used,
                          recommendation_id=rec.id, created_at=datetime.now(timezone.utc))
    db.add(reply)
    await db.flush()
    await db.refresh(question)
    await db.refresh(reply)
    await _prune(db, ctx.org_id, ctx.user_id)
    out = schemas.ChatSendOut(user=_out(question), assistant=_out(reply))
    await db.commit()
    return out


async def _prune(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    cutoff = (await db.execute(select(AIChatMessage.seq).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id)
                               .order_by(desc(AIChatMessage.seq)).offset(MAX_KEPT_MESSAGES).limit(1))).scalar_one_or_none()
    if cutoff is not None:
        await db.execute(delete(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id, AIChatMessage.seq <= cutoff))


async def clear(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """Delete this person's whole conversation (and with it the advisor's memory of it). The History tab's log is not touched."""
    res = await db.execute(delete(AIChatMessage).where(AIChatMessage.organization_id == org_id, AIChatMessage.user_id == user_id))
    await db.commit()
    return res.rowcount or 0
