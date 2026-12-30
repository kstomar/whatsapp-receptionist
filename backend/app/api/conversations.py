from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update

from app.agents import handoff
from app.agents.context import Reply
from app.agents.summary import summarise
from app.api.deps import CurrentUser, Session, as_dict, find
from app.models import Conversation, Customer, HandoffEvent, Message, MessageTemplate, User
from app.queue import enqueue
from app.services import files, outbox
from app.services.consent import window_open
from app.services.llm import LLMError

router = APIRouter(prefix="/conversations", tags=["conversations"])


class StaffReply(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class TemplateReply(BaseModel):
    template_id: int
    values: list[str] = Field(default_factory=list, max_length=20)


def customer_brief(customer: Customer) -> dict:
    return as_dict(customer, label=customer.label)


def conversation_dict(conversation: Conversation, **extra) -> dict:
    return as_dict(conversation, "state", "state_version", customer=customer_brief(conversation.customer),
                   window_open=window_open(conversation), **extra)


@router.get("")
async def list_conversations(user: CurrentUser, session: Session, mode: str | None = None, search: str = "",
                             limit: int = Query(50, le=200), offset: int = 0):
    query = select(Conversation).join(Customer).order_by(Conversation.last_message_at.desc().nulls_last())
    if mode:
        query = query.where(Conversation.mode == mode)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.where(or_(Customer.name.ilike(term), Customer.profile_name.ilike(term), Customer.phone.ilike(term)))
    conversations = list(await session.scalars(query.limit(limit).offset(offset)))
    newest = select(func.max(Message.id)).where(Message.conversation_id.in_([c.id for c in conversations])).group_by(Message.conversation_id)
    previews = {m.conversation_id: m for m in await session.scalars(select(Message).where(Message.id.in_(newest)))}
    names = {u.id: u.name for u in await session.scalars(select(User))}
    return [conversation_dict(c, preview=(previews[c.id].body or f"[{previews[c.id].type}]")[:120] if c.id in previews else "",
                              assigned_to=names.get(c.assigned_user_id)) for c in conversations]


@router.get("/{conversation_id}")
async def show(conversation_id: int, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    events = await session.scalars(select(HandoffEvent).where(HandoffEvent.conversation_id == conversation_id).order_by(HandoffEvent.id.desc()).limit(10))
    assignee = await session.get(User, conversation.assigned_user_id) if conversation.assigned_user_id else None
    return conversation_dict(conversation, handoffs=[as_dict(e) for e in events], assigned_to=assignee.name if assignee else None)


@router.get("/{conversation_id}/messages")
async def messages(conversation_id: int, user: CurrentUser, session: Session, before: int | None = None, limit: int = Query(60, le=200)):
    query = select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id.desc()).limit(limit)
    if before:
        query = query.where(Message.id < before)
    return [as_dict(m, "media_path", "media_id", "wa_message_id", has_media=bool(m.media_path)) for m in list(await session.scalars(query))[::-1]]


@router.post("/{conversation_id}/read", status_code=204)
async def mark_read(conversation_id: int, user: CurrentUser, session: Session):
    await session.execute(update(Conversation).where(Conversation.id == conversation_id).values(unread_count=0))
    await session.commit()


@router.post("/{conversation_id}/takeover")
async def take_over(conversation_id: int, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    await session.refresh(conversation, with_for_update={"of": Conversation})
    await handoff.start(session, conversation, "staff_takeover")
    conversation.assigned_user_id = user.id
    # Bot replies not sent yet would talk over the staff member.
    await session.execute(update(Message).where(Message.conversation_id == conversation_id, Message.status == "queued", Message.sender == "bot")
                          .values(status="failed", error="Stopped: staff took over"))
    await session.commit()
    return conversation_dict(conversation)


@router.post("/{conversation_id}/release")
async def release(conversation_id: int, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    await handoff.finish(session, conversation)
    conversation.state, conversation.state_version = {}, conversation.state_version + 1
    await session.commit()
    return conversation_dict(conversation)


@router.post("/{conversation_id}/messages", status_code=201)
async def reply(conversation_id: int, data: StaffReply, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    if conversation.mode != "human":
        raise HTTPException(409, "Take over the conversation before replying")
    if not window_open(conversation):
        raise HTTPException(409, "The 24-hour window has closed. Send an approved template instead.")
    message = outbox.queue_reply(session, conversation, Reply(data.text.strip()), sender="staff")
    await session.commit()
    await enqueue("send_outbox", conversation_id)
    return as_dict(message, "media_path")


@router.post("/{conversation_id}/template", status_code=201)
async def send_template(conversation_id: int, data: TemplateReply, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    template = await find(session, MessageTemplate, data.template_id)
    try:
        message = outbox.queue_template(session, conversation, template, data.values, sender="staff")
    except outbox.NotAllowed as error:
        raise HTTPException(409, str(error)) from None
    await session.commit()
    await enqueue("send_outbox", conversation_id)
    return as_dict(message, "media_path")


@router.post("/{conversation_id}/summary")
async def refresh_summary(conversation_id: int, user: CurrentUser, session: Session):
    conversation = await find(session, Conversation, conversation_id)
    try:
        await summarise(session, conversation)
    except LLMError as error:
        raise HTTPException(502, f"The language model failed: {error}") from None
    await session.commit()
    return {"summary": conversation.summary, "summarised_at": conversation.summarised_at}


@router.get("/messages/{message_id}/media")
async def media(message_id: int, user: CurrentUser, session: Session):
    message = await find(session, Message, message_id)
    if not message.media_path or not files.resolve(message.media_path).is_file():
        raise HTTPException(404, "File not found")
    inline = message.media_mime in files.IMAGE_TYPES or message.media_mime in files.AUDIO_TYPES
    return FileResponse(files.resolve(message.media_path), media_type=message.media_mime if inline else "application/octet-stream",
                        filename=message.media_name or files.resolve(message.media_path).name,
                        content_disposition_type="inline" if inline else "attachment", headers={"X-Content-Type-Options": "nosniff"})
