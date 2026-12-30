"""Outbound messages. Rows are written in the same transaction as the work that caused them, then sent in order."""
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.context import Reply
from app.db import SessionLocal
from app.models import Conversation, Message, MessageTemplate
from app.queue import enqueue, lock
from app.services.consent import window_open
from app.services.whatsapp import Client, SendError

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 6


class NotAllowed(Exception):
    """WhatsApp rules do not permit this message now."""


def queue_reply(session: AsyncSession, conversation: Conversation, reply: Reply, *, sender: str = "bot", language: str = "",
                button: str = "Choose") -> Message:
    payload: dict = {}
    if reply.options:
        payload = {"options": reply.options, "button": button}
    if reply.location:
        payload = {"location": reply.location}
    return _queue(session, conversation, type=reply.type, body=reply.body, payload=payload, sources=reply.sources, sender=sender,
                  language=language)


def queue_template(session: AsyncSession, conversation: Conversation, template: MessageTemplate, values: list[str], *,
                   sender: str = "system") -> Message:
    if template.status != "APPROVED":
        raise NotAllowed("This template is not approved by Meta yet")
    if conversation.customer.opt_in_status != "opted_in":
        raise NotAllowed("The customer has not opted in to receive messages")
    expected = template_variables(template.body)
    if len(values) != expected or not all(v.strip() for v in values):
        raise NotAllowed(f"This template needs {expected} values")
    body = template.body
    for index, value in enumerate(values, 1):
        body = body.replace(f"{{{{{index}}}}}", value)
    return _queue(session, conversation, type="template", body=body, sender=sender, language=template.language, payload={
        "template": {"name": template.name, "language": template.language, "values": values}})


def template_variables(body: str) -> int:
    import re
    return len(set(re.findall(r"\{\{(\d+)\}\}", body)))


def _queue(session: AsyncSession, conversation: Conversation, **values) -> Message:
    message = Message(conversation_id=conversation.id, direction="out", status="queued", next_attempt_at=datetime.now(UTC), **values)
    session.add(message)
    conversation.last_message_at = datetime.now(UTC)
    return message


async def send_pending(conversation_id: int) -> None:
    """Send queued messages one at a time, oldest first. Raises LockBusy if another worker is already sending."""
    async with lock(f"outbox:{conversation_id}"):
        while True:
            async with SessionLocal() as session:
                message = await session.scalar(select(Message).where(
                    Message.conversation_id == conversation_id, Message.status == "queued").order_by(Message.id).limit(1))
                if message is None:
                    return
                wait = (message.next_attempt_at - datetime.now(UTC)).total_seconds() if message.next_attempt_at else 0
                if wait > 0:
                    await enqueue("send_outbox", conversation_id, defer_seconds=wait)
                    return
                conversation = await session.get(Conversation, conversation_id)
                await _send(session, conversation, message)
                await session.commit()


async def _send(session: AsyncSession, conversation: Conversation, message: Message) -> None:
    if message.type == "template" and conversation.customer.opt_in_status == "opted_out":
        message.status, message.error = "failed", "Customer opted out"
        return
    if message.type != "template" and not window_open(conversation):
        message.status, message.error = "failed", "The 24-hour window has closed; use an approved template"
        return
    message.attempts += 1
    try:
        message.wa_message_id = await (await Client.load(session)).send(message, conversation.customer)
        message.status, message.error = "sent", ""
    except SendError as error:
        message.error = str(error)
        if error.retryable and message.attempts < MAX_ATTEMPTS:
            message.next_attempt_at = datetime.now(UTC) + timedelta(seconds=min(300, 2 ** message.attempts))
        else:
            message.status = "failed"
            log.error("Message %s failed permanently: %s", message.id, error)
