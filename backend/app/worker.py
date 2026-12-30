"""Background worker: arq app.worker.WorkerSettings"""
import logging
from datetime import UTC, datetime, timedelta

from arq import Retry, cron, func
from sqlalchemy import or_, select

from app.agents.summary import summarise
from app.config import get_config
from app.db import SessionLocal
from app.models import Appointment, Conversation, KnowledgeSource, Lead, Message
from app.queue import LockBusy, enqueue, lock, redis_settings
from app.services import crm, google_calendar, knowledge, outbox, reminders, turns
from app.services.google_calendar import CalendarError
from app.services.llm import LLMError

log = logging.getLogger(__name__)


async def process_conversation(ctx, conversation_id: int) -> None:
    try:
        await turns.process_conversation(conversation_id)
    except LockBusy:
        raise Retry(defer=1) from None
    except Exception as error:
        log.warning("Conversation %s will be retried: %s: %s", conversation_id, type(error).__name__, error)
        raise Retry(defer=2 * ctx["job_try"]) from error


async def send_outbox(ctx, conversation_id: int) -> None:
    try:
        await outbox.send_pending(conversation_id)
    except LockBusy:
        raise Retry(defer=1) from None


async def index_source(ctx, source_id: int) -> None:
    await knowledge.index_source(source_id)


async def search_knowledge(ctx, query: str) -> list[dict]:
    """Runs here, not in the API, so the embedding model is held in memory only once."""
    async with SessionLocal() as session:
        return [vars(p) for p in await knowledge.search(session, query)]


async def summarise_conversation(ctx, conversation_id: int) -> None:
    async with SessionLocal() as session:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is None:
            return
        try:
            await summarise(session, conversation)
        except LLMError as error:
            raise Retry(defer=60 * ctx["job_try"]) from error
        await session.commit()


async def send_reminders(ctx) -> None:
    await reminders.send_due()


async def sweep(ctx) -> None:
    """Safety net: anything stored but not finished (lost job, restart) is queued again."""
    now = datetime.now(UTC)
    async with SessionLocal() as session:
        waiting = set(await session.scalars(select(Message.conversation_id).where(
            Message.direction == "in", Message.processed_at.is_(None), Message.created_at < now - timedelta(seconds=30)).distinct().limit(200)))
        unsent = set(await session.scalars(select(Message.conversation_id).where(
            Message.status == "queued", Message.next_attempt_at < now - timedelta(seconds=30)).distinct().limit(200)))
        stuck = list(await session.scalars(select(KnowledgeSource.id).where(
            KnowledgeSource.status.in_(("pending", "processing")), KnowledgeSource.updated_at < now - timedelta(minutes=10)).limit(20)))
        idle = list(await session.scalars(select(Conversation.id).where(
            Conversation.last_message_at < now - timedelta(minutes=15), Conversation.last_inbound_at > now - timedelta(days=2),
            or_(Conversation.summarised_at.is_(None), Conversation.summarised_at < Conversation.last_message_at)).limit(20)))
    for conversation_id in waiting:
        await enqueue("process_conversation", conversation_id)
    for conversation_id in unsent:
        await enqueue("send_outbox", conversation_id)
    for source_id in stuck:
        await enqueue("index_source", source_id)
    for conversation_id in idle:
        await enqueue("summarise_conversation", conversation_id)


async def sync_external(ctx) -> None:
    """Push appointment changes to Google Calendar and leads to the CRM, with retries."""
    try:
        async with lock("sync-external", ttl_seconds=60), SessionLocal() as session:
            for appointment in list(await session.scalars(select(Appointment).where(
                    Appointment.calendar_pending, Appointment.calendar_attempts < 20).order_by(Appointment.updated_at).limit(25))):
                try:
                    await google_calendar.sync_appointment(session, appointment)
                except CalendarError as error:
                    appointment.calendar_attempts += 1
                    appointment.calendar_error = str(error)[:500]
                await session.commit()
            for lead in list(await session.scalars(select(Lead).where(
                    Lead.crm_pending, Lead.crm_attempts < 20).order_by(Lead.updated_at).limit(25))):
                try:
                    await crm.sync_lead(session, lead)
                except crm.CrmError as error:
                    lead.crm_attempts += 1
                    lead.crm_error = str(error)[:500]
                await session.commit()
    except LockBusy:
        pass


async def startup(ctx) -> None:
    get_config().validate_secrets()
    logging.basicConfig(level=get_config().log_level)


class WorkerSettings:
    functions = [process_conversation, send_outbox, index_source, summarise_conversation,
                 func(search_knowledge, keep_result=30, max_tries=1)]
    cron_jobs = [
        cron(send_reminders, second=5, timeout=50),
        cron(sweep, second=35, timeout=50),
        cron(sync_external, second={0, 20, 40}, timeout=300),
    ]
    on_startup = startup
    redis_settings = redis_settings()
    max_jobs = 10
    max_tries = 60
    job_timeout = 240
    keep_result = 0
    health_check_interval = 30
