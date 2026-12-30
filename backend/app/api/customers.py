import csv
import io
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.conversations import customer_brief
from app.api.deps import CurrentUser, Session, apply, as_dict, find, owner_only
from app.models import Appointment, Conversation, Customer, Lead, Message
from app.queue import get_redis
from app.services import booking, consent, files

router = APIRouter(tags=["customers"])


class CustomerUpdate(BaseModel):
    name: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=255)
    notes: str | None = Field(None, max_length=5000)


class ConsentUpdate(BaseModel):
    opted_in: bool
    source: str = Field(min_length=3, max_length=200, description="How consent was given, for your records")


class LeadUpdate(BaseModel):
    status: Literal["new", "contacted", "qualified", "won", "lost"] | None = None
    requirement: str | None = Field(None, max_length=5000)
    preferred_time: str | None = Field(None, max_length=200)
    budget: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=5000)


def lead_dict(lead: Lead) -> dict:
    return as_dict(lead, customer=customer_brief(lead.customer), service=lead.service.name if lead.service else None)


@router.get("/customers")
async def list_customers(user: CurrentUser, session: Session, search: str = "", limit: int = Query(50, le=200), offset: int = 0):
    query = select(Customer, Conversation.id, Conversation.last_message_at).outerjoin(Conversation)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.where(or_(*(c.ilike(term) for c in (Customer.name, Customer.profile_name, Customer.phone, Customer.email))))
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = await session.execute(query.order_by(Customer.id.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [customer_brief(c) | {"conversation_id": i, "last_message_at": m} for c, i, m in rows]}


@router.get("/customers/{customer_id}")
async def show_customer(customer_id: int, user: CurrentUser, session: Session):
    from app.api.appointments import appointment_dict
    customer = await find(session, Customer, customer_id)
    conversation = await session.scalar(select(Conversation).where(Conversation.customer_id == customer_id))
    leads = await session.scalars(select(Lead).where(Lead.customer_id == customer_id).order_by(Lead.id.desc()))
    appointments = await session.scalars(select(Appointment).where(Appointment.customer_id == customer_id).order_by(Appointment.starts_at.desc()))
    return customer_brief(customer) | {
        "conversation_id": conversation.id if conversation else None, "summary": conversation.summary if conversation else "",
        "leads": [lead_dict(x) for x in leads], "appointments": [appointment_dict(a) for a in appointments]}


@router.patch("/customers/{customer_id}")
async def update_customer(customer_id: int, data: CustomerUpdate, user: CurrentUser, session: Session):
    customer = await find(session, Customer, customer_id)
    apply(customer, data)
    await session.commit()
    return customer_brief(customer)


@router.post("/customers/{customer_id}/consent")
async def set_consent(customer_id: int, data: ConsentUpdate, user: CurrentUser, session: Session):
    customer = await find(session, Customer, customer_id)
    (consent.opt_in if data.opted_in else consent.opt_out)(customer, f"{data.source} (recorded by {user.email})")
    await session.commit()
    return customer_brief(customer)


@router.delete("/customers/{customer_id}", status_code=204, dependencies=[Depends(owner_only)])
async def erase_customer(customer_id: int, session: Session):
    """Erase a person's data on request: messages, files, leads and appointments."""
    from app.services.google_calendar import sync_appointment
    customer = await find(session, Customer, customer_id)
    for appointment in list(await session.scalars(select(Appointment).where(
            Appointment.customer_id == customer_id, Appointment.calendar_event_id.is_not(None)))):
        await booking.cancel(session, appointment)
        await sync_appointment(session, appointment)
    conversation_id = await session.scalar(select(Conversation.id).where(Conversation.customer_id == customer_id))
    paths = list(await session.scalars(select(Message.media_path).where(Message.conversation_id == conversation_id, Message.media_path.is_not(None))))
    await session.delete(customer)
    await session.commit()
    for path in paths:
        files.remove(path)
    if conversation_id:
        await (await get_redis()).delete(f"state:{conversation_id}")


@router.get("/leads")
async def list_leads(user: CurrentUser, session: Session, status: str | None = None, limit: int = Query(100, le=500), offset: int = 0):
    query = select(Lead).order_by(Lead.updated_at.desc()).limit(limit).offset(offset)
    if status:
        query = query.where(Lead.status == status)
    return [lead_dict(lead) for lead in await session.scalars(query)]


@router.get("/leads.csv")
async def export_leads(user: CurrentUser, session: Session):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "created", "status", "name", "phone", "email", "service", "requirement", "preferred_time", "budget"])
    for lead in await session.scalars(select(Lead).order_by(Lead.id)):
        row = [lead.id, lead.created_at.isoformat(), lead.status, lead.customer.label, lead.customer.phone or "", lead.customer.email,
               lead.service.name if lead.service else "", lead.requirement, lead.preferred_time, lead.budget]
        # A leading quote stops spreadsheets from running customer text as a formula.
        writer.writerow([f"'{v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t") else v for v in row])
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=leads.csv"})


@router.patch("/leads/{lead_id}")
async def update_lead(lead_id: int, data: LeadUpdate, user: CurrentUser, session: Session):
    lead = await find(session, Lead, lead_id)
    apply(lead, data)
    lead.crm_pending, lead.crm_attempts = True, 0
    from sqlalchemy.exc import IntegrityError
    try:
        await session.commit()
    except IntegrityError:
        from fastapi import HTTPException
        raise HTTPException(409, "This customer already has another open lead") from None
    return lead_dict(lead)
