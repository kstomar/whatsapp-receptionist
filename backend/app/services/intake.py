"""Webhook intake: store and deduplicate quickly, then hand over to the worker."""
import json
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation, Customer, Message
from app.queue import enqueue
from app.security import signature_valid
from app.services.settings import get_integration
from app.services.whatsapp import Inbound, Status, parse_webhook

STATUS_ORDER = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}
IGNORED = {"reaction", "sticker", "system", "unsupported"}


# Used only while WhatsApp is in simulator mode, and never saved, so they can never authorise live traffic.
SIMULATED_SECRET, SIMULATED_PHONE_ID = "simulator-app-secret", "simulator-phone"


class InvalidSignature(Exception):
    pass


async def receive(session: AsyncSession, body: bytes, signature: str | None) -> dict:
    """Used by the public webhook and by the simulator, so both follow exactly the same path."""
    config = await get_integration(session, "whatsapp")
    simulated = config["mode"] == "simulator"
    if not signature_valid(body, signature, SIMULATED_SECRET if simulated else config["app_secret"]):
        raise InvalidSignature
    messages, statuses = parse_webhook(json.loads(body), SIMULATED_PHONE_ID if simulated else config["phone_number_id"])
    conversations = {c for m in messages if (c := await _store(session, m))}
    for status in statuses:
        await apply_status(session, status)
    await session.commit()
    for conversation_id in conversations:
        # If Redis is down this raises, Meta retries, and the sweeper picks up the stored message.
        await enqueue("process_conversation", conversation_id)
    return {"accepted": len(conversations), "statuses": len(statuses)}


async def _customer(session: AsyncSession, inbound: Inbound) -> Customer:
    values = {"phone": inbound.phone, "wa_user_id": inbound.user_id, "profile_name": inbound.profile_name}
    await session.execute(insert(Customer).values(**values, name="", email="", notes="", language="", opt_in_status="unknown",
                                                  opt_in_source="").on_conflict_do_nothing())
    matches = [c for c in (Customer.wa_user_id == inbound.user_id if inbound.user_id else None,
                           Customer.phone == inbound.phone if inbound.phone else None) if c is not None]
    found = list(await session.scalars(select(Customer).where(or_(*matches)).order_by(Customer.id)))
    customer = next((c for c in found if inbound.user_id and c.wa_user_id == inbound.user_id), found[0])
    if len(found) == 1:  # link whichever identifier was missing
        customer.phone = customer.phone or inbound.phone
        customer.wa_user_id = inbound.user_id or customer.wa_user_id
    customer.profile_name = inbound.profile_name or customer.profile_name
    return customer


async def _store(session: AsyncSession, inbound: Inbound) -> int | None:
    customer = await _customer(session, inbound)
    if inbound.new_phone:
        taken = await session.scalar(select(Customer.id).where(Customer.phone == inbound.new_phone))
        if taken is None:
            customer.phone = inbound.new_phone
    if inbound.type in IGNORED:
        return None
    await session.flush()
    await session.execute(insert(Conversation).values(
        customer_id=customer.id, mode="bot", handoff_reason="", unread_count=0, failed_answers=0, state={}, state_version=0,
        summary="").on_conflict_do_nothing(index_elements=["customer_id"]))
    conversation_id = await session.scalar(select(Conversation.id).where(Conversation.customer_id == customer.id))
    message_id = await session.scalar(insert(Message).values(
        conversation_id=conversation_id, direction="in", sender="customer", wa_message_id=inbound.wa_message_id, type=inbound.type,
        body=inbound.body, payload={"choice": inbound.choice} if inbound.choice else {}, media_id=inbound.media_id,
        media_mime=inbound.media_mime, media_name=inbound.media_name, media_text="", language="", intent="", sources=[],
        status="received", error="", attempts=0).on_conflict_do_nothing(index_elements=["wa_message_id"]).returning(Message.id))
    if message_id is None:
        return None  # Meta delivers at least once; this one is already stored
    await session.execute(update(Conversation).where(Conversation.id == conversation_id).values(
        last_inbound_at=func.greatest(func.coalesce(Conversation.last_inbound_at, inbound.sent_at), inbound.sent_at),
        last_message_at=datetime.now(UTC), unread_count=Conversation.unread_count + 1))
    return conversation_id


async def apply_status(session: AsyncSession, status: Status) -> None:
    message = await session.scalar(select(Message).where(Message.wa_message_id == status.wa_message_id).with_for_update())
    if message is None:
        return
    if status.status == "failed":
        message.status, message.error = "failed", status.error[:500]
    elif STATUS_ORDER.get(status.status, -1) > STATUS_ORDER.get(message.status, 3):  # statuses can arrive out of order
        message.status = status.status
