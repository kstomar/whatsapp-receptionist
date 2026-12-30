"""Appointment changes. Every path (bot or dashboard) goes through these functions."""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment, Customer, Reminder, Service
from app.services.availability import find_slots
from app.services.settings import get_business


class SlotUnavailable(Exception):
    pass


async def _verify(session: AsyncSession, service: Service, staff_id: int, start: datetime, exclude: int | None = None):
    business = await get_business(session)
    day = start.astimezone(ZoneInfo(business.timezone)).date()
    slots = await find_slots(session, service, day, day, staff_id=staff_id, exclude_appointment=exclude)
    slot = next((s for s in slots if s.start == start), None)
    if slot is None:
        raise SlotUnavailable
    return slot, slot.end + timedelta(minutes=business.buffer_minutes)


async def book(session: AsyncSession, customer: Customer, service: Service, staff_id: int, start: datetime,
               *, source: str = "whatsapp", notes: str = "") -> Appointment:
    slot, blocked_until = await _verify(session, service, staff_id, start)
    appointment = Appointment(customer=customer, service=service, staff_id=staff_id, starts_at=slot.start,
                              ends_at=slot.end, blocked_until=blocked_until, source=source, notes=notes)
    try:
        async with session.begin_nested():
            session.add(appointment)
            await session.flush()
    except IntegrityError as error:
        raise SlotUnavailable from error  # someone else won the race
    await session.refresh(appointment)
    await schedule_reminders(session, appointment)
    return appointment


async def reschedule(session: AsyncSession, appointment: Appointment, staff_id: int, start: datetime) -> Appointment:
    if appointment.status != "booked":
        raise SlotUnavailable
    slot, blocked_until = await _verify(session, appointment.service, staff_id, start, appointment.id)
    try:
        async with session.begin_nested():
            await session.execute(update(Appointment).where(Appointment.id == appointment.id).values(
                staff_id=staff_id, starts_at=slot.start, ends_at=slot.end, blocked_until=blocked_until,
                calendar_pending=True, calendar_attempts=0))
    except IntegrityError as error:
        raise SlotUnavailable from error
    await session.refresh(appointment)
    await schedule_reminders(session, appointment)
    return appointment


async def cancel(session: AsyncSession, appointment: Appointment) -> None:
    appointment.status = "cancelled"
    appointment.calendar_pending = True
    appointment.calendar_attempts = 0
    await session.execute(update(Reminder).where(Reminder.appointment_id == appointment.id,
                                                 Reminder.status == "pending").values(status="cancelled"))
    await session.flush()


async def schedule_reminders(session: AsyncSession, appointment: Appointment) -> None:
    business = await get_business(session)
    await session.execute(delete(Reminder).where(Reminder.appointment_id == appointment.id))
    for hours in sorted({int(h) for h in business.reminder_hours if int(h) > 0}):
        due = appointment.starts_at - timedelta(hours=hours)
        if due > datetime.now(UTC):
            session.add(Reminder(appointment_id=appointment.id, hours_before=hours, due_at=due))
    await session.flush()


async def upcoming(session: AsyncSession, customer_id: int) -> list[Appointment]:
    return list(await session.scalars(select(Appointment).where(
        Appointment.customer_id == customer_id, Appointment.status == "booked",
        Appointment.starts_at > datetime.now(UTC)).order_by(Appointment.starts_at)))
