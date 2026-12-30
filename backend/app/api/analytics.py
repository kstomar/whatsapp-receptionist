from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, case, cast, func, select

from app.api.appointments import appointment_dict
from app.api.deps import CurrentUser, Session, owner_only
from app.models import Appointment, Conversation, HandoffEvent, KnowledgeSource, Lead, Message, Service, UsageRecord
from app.services.settings import get_business, get_integration, local_now

router = APIRouter(tags=["analytics"])


async def count(session, model, *where) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def local_day(column, timezone: str):
    return cast(func.timezone(timezone, column), Date)


@router.get("/overview")
async def overview(user: CurrentUser, session: Session):
    business = await get_business(session)
    now = local_now(business)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    upcoming = await session.scalars(select(Appointment).where(Appointment.status == "booked", Appointment.starts_at >= now)
                                     .order_by(Appointment.starts_at).limit(6))
    whatsapp, llm = await get_integration(session, "whatsapp"), await get_integration(session, "llm")
    return {
        "waiting_for_staff": await count(session, Conversation, Conversation.mode == "human"),
        "messages_today": await count(session, Message, Message.direction == "in", Message.created_at >= today),
        "new_leads_today": await count(session, Lead, Lead.created_at >= today),
        "appointments_today": await count(session, Appointment, Appointment.status == "booked", Appointment.starts_at >= today, Appointment.starts_at < tomorrow),
        "failed_messages_today": await count(session, Message, Message.status == "failed", Message.created_at >= today),
        "upcoming": [appointment_dict(a) for a in upcoming],
        "setup": {
            "business": business.name != "My Business" and bool(business.address),
            "services": await count(session, Service, Service.is_active) > 0,
            "knowledge": await count(session, KnowledgeSource, KnowledgeSource.status == "ready") > 0,
            "llm": llm["provider"] != "mock", "whatsapp": whatsapp["mode"] == "live"},
    }


@router.get("/analytics")
async def analytics(user: CurrentUser, session: Session, days: int = Query(30, ge=1, le=365)):
    business = await get_business(session)
    zone, today = business.timezone, local_now(business).date()
    since = datetime.now(UTC) - timedelta(days=days)
    dates = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]

    async def daily(model, column, *where) -> dict:
        day = local_day(column, zone)
        return dict((await session.execute(select(day, func.count()).select_from(model).where(column >= since - timedelta(days=1), *where).group_by(day))).all())

    async def grouped(column, *where) -> list[dict]:
        rows = await session.execute(select(column, func.count()).where(*where).group_by(column).order_by(func.count().desc()))
        return [{"name": name or "unknown", "count": total} for name, total in rows]

    incoming = await daily(Message, Message.created_at, Message.direction == "in")
    outgoing = await daily(Message, Message.created_at, Message.direction == "out")
    leads = await daily(Lead, Lead.created_at)
    booked = await daily(Appointment, Appointment.created_at)
    active = await session.scalar(select(func.count(func.distinct(Message.conversation_id))).where(Message.created_at >= since, Message.direction == "in")) or 0
    handed = await session.scalar(select(func.count(func.distinct(HandoffEvent.conversation_id))).where(HandoffEvent.started_at >= since)) or 0
    services = await session.execute(select(Service.name, func.count()).join(Appointment, Appointment.service_id == Service.id)
                                     .where(Appointment.created_at >= since).group_by(Service.name).order_by(func.count().desc()).limit(8))
    return {
        "daily": [{"day": d.isoformat(), "received": incoming.get(d, 0), "sent": outgoing.get(d, 0), "leads": leads.get(d, 0),
                   "appointments": booked.get(d, 0)} for d in dates],
        "active_conversations": active, "handoffs": handed,
        "handled_by_ai_percent": round(100 * max(0, active - handed) / active) if active else None,
        "leads": await count(session, Lead, Lead.created_at >= since),
        "appointments": await count(session, Appointment, Appointment.created_at >= since),
        "intents": await grouped(Message.intent, Message.created_at >= since, Message.intent != ""),
        "languages": await grouped(Message.language, Message.created_at >= since, Message.direction == "in", Message.language != ""),
        "handoff_reasons": await grouped(HandoffEvent.reason, HandoffEvent.started_at >= since),
        "appointment_statuses": await grouped(Appointment.status, Appointment.created_at >= since),
        "services": [{"name": n, "count": c} for n, c in services],
    }


@router.get("/usage", dependencies=[Depends(owner_only)])
async def usage(session: Session, days: int = Query(30, ge=1, le=365)):
    business = await get_business(session)
    today, since = local_now(business).date(), datetime.now(UTC) - timedelta(days=days)
    totals = (func.count().label("requests"), func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
              func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
              func.coalesce(func.sum(UsageRecord.cost_usd), 0).label("cost_usd"),
              func.sum(case((UsageRecord.success, 0), else_=1)).label("failures"))

    def row(r) -> dict:
        return {**r._mapping, "cost_usd": float(r.cost_usd), "failures": int(r.failures or 0)}

    total = (await session.execute(select(*totals).where(UsageRecord.created_at >= since))).one()
    models = await session.execute(select(UsageRecord.provider, UsageRecord.model, UsageRecord.purpose, *totals,
                                          func.round(func.avg(UsageRecord.latency_ms)).label("latency_ms"))
                                   .where(UsageRecord.created_at >= since).group_by(UsageRecord.provider, UsageRecord.model, UsageRecord.purpose))
    day = local_day(UsageRecord.created_at, business.timezone)
    costs = dict((await session.execute(select(day, func.sum(UsageRecord.cost_usd)).where(UsageRecord.created_at >= since - timedelta(days=1)).group_by(day))).all())
    delivered = await session.execute(select(Message.type, func.count()).where(
        Message.direction == "out", Message.created_at >= since, Message.status.in_(("sent", "delivered", "read"))).group_by(Message.type))
    return {"total": row(total), "models": [row(m) | {"latency_ms": int(m.latency_ms or 0)} for m in models],
            "daily": [{"day": (today - timedelta(days=i)).isoformat(), "cost_usd": float(costs.get(today - timedelta(days=i), 0))} for i in range(days - 1, -1, -1)],
            "whatsapp_messages": [{"type": t, "count": c} for t, c in delivered]}
