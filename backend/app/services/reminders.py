"""Appointment reminders: only for opted-in customers, and only in a form WhatsApp permits."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.agents.context import Reply
from app.db import SessionLocal
from app.models import Appointment, Conversation, Customer, MessageTemplate, Reminder
from app.queue import enqueue
from app.services import outbox
from app.services.consent import window_open
from app.services.i18n import t, when
from app.services.settings import get_business

TEMPLATE_LANGUAGES = {"en": ["en", "en_US", "en_GB"], "hi": ["hi"], "hinglish": ["en", "en_US", "hi"]}


async def send_due() -> int:
    """Create messages for due reminders. Row locks stop two workers sending the same one."""
    conversations: set[int] = set()
    async with SessionLocal() as session:
        business = await get_business(session)
        due = list(await session.scalars(select(Reminder).where(Reminder.status == "pending", Reminder.due_at <= datetime.now(UTC))
                                         .order_by(Reminder.due_at).limit(100).with_for_update(skip_locked=True)))
        for reminder in due:
            appointment = await session.get(Appointment, reminder.appointment_id)
            reason = _blocked(reminder, appointment)
            if reason:
                reminder.status, reminder.reason = "skipped", reason
                continue
            conversation = await _conversation(session, appointment.customer)
            message, reason = await _message(session, business, conversation, appointment)
            if message is None:
                reminder.status, reminder.reason = "skipped", reason
                continue
            await session.flush()
            reminder.status, reminder.message_id = "sent", message.id
            conversations.add(conversation.id)
        await session.commit()
    for conversation_id in conversations:
        await enqueue("send_outbox", conversation_id)
    return len(conversations)


def _blocked(reminder: Reminder, appointment: Appointment) -> str:
    now = datetime.now(UTC)
    if appointment.status != "booked":
        return "Appointment is no longer booked"
    if appointment.starts_at <= now:
        return "Appointment has started"
    if now - reminder.due_at > timedelta(hours=max(1, reminder.hours_before / 2)):
        return "Too late to be useful"
    if appointment.customer.opt_in_status != "opted_in":
        return "Customer has not opted in"
    return ""


async def _conversation(session, customer: Customer) -> Conversation:
    conversation = await session.scalar(select(Conversation).where(Conversation.customer_id == customer.id))
    if conversation is None:
        conversation = Conversation(customer=customer, state={}, mode="bot")
        session.add(conversation)
        await session.flush()
    return conversation


async def _message(session, business, conversation, appointment):
    language = conversation.customer.language or business.default_language
    label = when(appointment.starts_at, business.timezone, language)
    templates = {m.language: m for m in await session.scalars(select(MessageTemplate).where(
        MessageTemplate.name == business.reminder_template, MessageTemplate.status == "APPROVED"))}
    template = next((templates[code] for code in TEMPLATE_LANGUAGES.get(language, ["en"]) if code in templates),
                    next(iter(templates.values()), None))
    if template is not None:
        values = [appointment.customer.label, appointment.service.name, label, business.name]
        try:
            return outbox.queue_template(session, conversation, template, values[:outbox.template_variables(template.body)]), ""
        except outbox.NotAllowed as error:
            return None, str(error)
    if window_open(conversation):
        body = t("reminder", language, service=appointment.service.name, when=label, business=business.name)
        return outbox.queue_reply(session, conversation, Reply(body), sender="system", language=language), ""
    return None, f"No approved template named '{business.reminder_template}' and the 24-hour window is closed"
