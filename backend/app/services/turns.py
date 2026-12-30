"""Runs customer messages through the agents, strictly in order per conversation."""
import logging
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.agents import handoff
from app.agents.context import Reply, Turn
from app.agents.graph import run_turn
from app.db import SessionLocal
from app.models import Conversation, Message
from app.queue import cache_state, enqueue, hit_limit, load_state, lock
from app.services import consent, media, outbox, safety
from app.services.i18n import t
from app.services.language import choose_language, detect_language
from app.services.settings import active_services, get_business
from app.services.whatsapp import Client, SendError

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


async def process_conversation(conversation_id: int) -> None:
    """Raises LockBusy when another worker holds this conversation; the job then retries."""
    async with lock(f"conversation:{conversation_id}", ttl_seconds=60):
        while message_id := await _next(conversation_id):
            await _process_safely(message_id)
            await enqueue("send_outbox", conversation_id)


async def _next(conversation_id: int) -> int | None:
    async with SessionLocal() as session:
        return await session.scalar(select(Message.id).where(
            Message.conversation_id == conversation_id, Message.direction == "in", Message.processed_at.is_(None))
            .order_by(Message.id).limit(1))


async def _process_safely(message_id: int) -> None:
    try:
        await process_message(message_id)
    except Exception as error:
        async with SessionLocal() as session:
            message = await session.get(Message, message_id)
            message.attempts += 1
            if message.attempts < MAX_ATTEMPTS:
                await session.commit()
                raise
            log.exception("Message %s failed %s times; handing over to staff", message_id, MAX_ATTEMPTS)
            conversation = await session.get(Conversation, message.conversation_id)
            message.processed_at, message.error = datetime.now(UTC), f"{type(error).__name__}: {error}"[:500]
            if conversation.mode == "bot":
                language = conversation.customer.language or "en"
                outbox.queue_reply(session, conversation, Reply(t("handoff", language)), language=language)
                await handoff.start(session, conversation, "system_error")
            await session.commit()


async def process_message(message_id: int) -> None:
    """All effects of a message (booking, replies, state) commit together with its processed mark, exactly once."""
    async with SessionLocal() as session:
        message = await session.get(Message, message_id)
        client = await Client.load(session)
        if not client.simulated and message.attempts == 0:
            try:
                await client.mark_read(message.wa_message_id)
            except SendError as error:
                log.info("Could not mark message as read: %s", error)
    if message.media_id:
        await media.prepare(message_id)

    async with SessionLocal() as session:
        message = await session.get(Message, message_id)
        conversation = await session.get(Conversation, message.conversation_id)
        business, customer = await get_business(session), conversation.customer
        spoken = message.type == "audio"
        content = (message.media_text if spoken else message.body).strip()
        previous = customer.language
        detected = previous if message.payload.get("choice") and previous else detect_language(content, previous)
        language = choose_language(detected, business.languages, business.default_language)
        message.language = language
        state = await load_state(conversation)
        replies: list[Reply] = []
        started_human = conversation.mode == "human"

        if safety.is_opt_out(content):
            consent.opt_out(customer, "whatsapp_keyword")
            state = {}
            replies.append(Reply(t("opted_out", language)))
        elif safety.is_opt_in(content):
            consent.opt_in(customer, "whatsapp_keyword")
            replies.append(Reply(t("opted_in", language)))
        elif started_human or not business.ai_enabled:
            pass  # stored and counted as unread; staff answer from the dashboard
        elif await hit_limit(f"customer:{customer.id}", business.hourly_message_limit, 3600):
            await handoff.start(session, conversation, "too_many_messages")
        elif message.type in ("video", "contacts", "location", "order") and not content:
            replies.append(Reply(t("unsupported", language)))
        elif spoken and not content:
            replies.append(Reply(t("voice_failed", language)))
        else:
            history = list(await session.scalars(select(Message).where(
                Message.conversation_id == conversation.id, Message.id < message.id, Message.type != "location")
                .order_by(Message.id.desc()).limit(12)))[::-1]
            turn = Turn(
                session=session, business=business, conversation=conversation, customer=customer, message=message, text=content,
                language=language, services=await active_services(session), draft=state, choice=message.payload.get("choice", ""),
                attachment="" if spoken else message.media_text or ("[unreadable file]" if message.media_id else ""),
                history=[{"role": "customer" if m.direction == "in" else "receptionist",
                          "text": (m.body or m.media_text or f"[{m.type}]")[:600]} for m in history])
            await run_turn(turn)
            message.intent = turn.understanding.get("intent") or ""
            replies, state = turn.replies, turn.draft

        # Staff may have taken over while the model was thinking: their decision wins. The row lock makes a
        # takeover that starts now wait until these replies are committed.
        with session.no_autoflush:
            committed_mode = await session.scalar(
                select(Conversation.mode).where(Conversation.id == conversation.id).with_for_update())
        if committed_mode == "human" and not started_human:
            await session.rollback()
            await _mark_processed(message_id)
            return
        if content:
            customer.language = language
        claimed = await session.execute(update(Message).where(Message.id == message.id, Message.processed_at.is_(None))
                                        .values(processed_at=datetime.now(UTC)))
        if claimed.rowcount != 1:
            await session.rollback()
            return
        for reply in replies:
            outbox.queue_reply(session, conversation, reply, language=language, button=t("choose", language))
        handed_over = conversation.mode == "human" and not started_human
        conversation.state, conversation.state_version = dict(state), conversation.state_version + 1
        await session.commit()
        await cache_state(conversation.id, conversation.state_version, conversation.state)
        if handed_over:
            await enqueue("summarise_conversation", conversation.id)


async def _mark_processed(message_id: int) -> None:
    async with SessionLocal() as session:
        await session.execute(update(Message).where(Message.id == message_id).values(processed_at=datetime.now(UTC)))
        await session.commit()
