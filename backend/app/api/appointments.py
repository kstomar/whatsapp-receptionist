from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select

from app.api.conversations import customer_brief
from app.api.deps import CurrentUser, Session, as_dict, find
from app.models import Appointment, Customer, Reminder, Service
from app.services import booking
from app.services.availability import find_slots
from app.services.booking import SlotUnavailable

router = APIRouter(prefix="/appointments", tags=["appointments"])


class NewAppointment(BaseModel):
    service_id: int
    staff_id: int
    starts_at: AwareDatetime
    customer_id: int | None = None
    phone: str | None = Field(None, pattern=r"^\+?\d{7,15}$")
    name: str = Field("", max_length=200)
    notes: str = Field("", max_length=2000)


class Move(BaseModel):
    staff_id: int
    starts_at: AwareDatetime


class Update(BaseModel):
    status: Literal["cancelled", "completed", "no_show"] | None = None
    notes: str | None = Field(None, max_length=2000)


def appointment_dict(a: Appointment) -> dict:
    return as_dict(a, "uid", customer=customer_brief(a.customer), service=a.service.name, staff=a.staff.name)


@router.get("")
async def list_appointments(user: CurrentUser, session: Session, start: date | None = None, end: date | None = None,
                            status: str | None = None, limit: int = Query(200, le=1000)):
    query = select(Appointment).order_by(Appointment.starts_at).limit(limit)
    if start:
        query = query.where(Appointment.starts_at >= datetime.combine(start, datetime.min.time(), UTC) - timedelta(hours=14))
    if end:
        query = query.where(Appointment.starts_at < datetime.combine(end, datetime.min.time(), UTC) + timedelta(hours=38))
    if status:
        query = query.where(Appointment.status == status)
    return [appointment_dict(a) for a in await session.scalars(query)]


@router.get("/slots")
async def slots(user: CurrentUser, session: Session, service_id: int, day: date, staff_id: int | None = None, exclude: int | None = None):
    service = await find(session, Service, service_id)
    found = await find_slots(session, service, day, day, staff_id=staff_id, exclude_appointment=exclude)
    return [{"staff_id": s.staff_id, "staff": s.staff_name, "starts_at": s.start, "ends_at": s.end} for s in found]


@router.post("", status_code=201)
async def create(data: NewAppointment, user: CurrentUser, session: Session):
    service = await find(session, Service, data.service_id)
    if data.customer_id:
        customer = await find(session, Customer, data.customer_id)
    elif data.phone:
        phone = data.phone.lstrip("+")
        customer = await session.scalar(select(Customer).where(Customer.phone == phone))
        if customer is None:
            customer = Customer(phone=phone, name=data.name)
            session.add(customer)
            await session.flush()
        customer.name = customer.name or data.name
    else:
        raise HTTPException(422, "Choose a customer or enter a phone number")
    try:
        appointment = await booking.book(session, customer, service, data.staff_id, data.starts_at, source="dashboard", notes=data.notes)
    except SlotUnavailable:
        raise HTTPException(409, "This time is not available") from None
    await session.commit()
    return appointment_dict(appointment)


@router.post("/{appointment_id}/move")
async def move(appointment_id: int, data: Move, user: CurrentUser, session: Session):
    appointment = await find(session, Appointment, appointment_id)
    try:
        await booking.reschedule(session, appointment, data.staff_id, data.starts_at)
    except SlotUnavailable:
        raise HTTPException(409, "This time is not available") from None
    await session.commit()
    return appointment_dict(appointment)


@router.patch("/{appointment_id}")
async def update(appointment_id: int, data: Update, user: CurrentUser, session: Session):
    appointment = await find(session, Appointment, appointment_id)
    if data.notes is not None:
        appointment.notes, appointment.calendar_pending = data.notes, True
    if data.status and data.status != appointment.status:
        if appointment.status != "booked":
            raise HTTPException(409, "Only a booked appointment can change status")
        if data.status == "cancelled":
            await booking.cancel(session, appointment)
        else:
            appointment.status = data.status
    await session.commit()
    return appointment_dict(appointment)


@router.get("/{appointment_id}/reminders")
async def reminders(appointment_id: int, user: CurrentUser, session: Session):
    return [as_dict(r) for r in await session.scalars(select(Reminder).where(Reminder.appointment_id == appointment_id).order_by(Reminder.due_at))]
