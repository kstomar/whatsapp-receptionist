import asyncio
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Appointment, BusinessSettings, Customer, Holiday, Reminder, Service, Staff, StaffHours, StaffTimeOff, WorkingHours
from app.services import booking, google_calendar
from app.services.availability import find_slots
from app.services.booking import SlotUnavailable
from app.services.google_calendar import CalendarError

ZONE = ZoneInfo("Asia/Kolkata")
DAY = datetime.now(ZONE).date() + timedelta(days=3)


def at(hour, minute=0, day=DAY):
    return datetime.combine(day, time(hour, minute), ZONE).astimezone(UTC)


async def times(session, service_name="Haircut", day=DAY, **kwargs):
    service = await session.scalar(select(Service).where(Service.name == service_name))
    return [s.start.astimezone(ZONE).strftime("%H:%M") for s in await find_slots(session, service, day, day, **kwargs)]


@pytest.fixture
async def session():
    async with SessionLocal() as value:
        yield value


async def setup(session, name="Asha", phone="9111111111"):
    customer = Customer(phone=phone, name=name)
    session.add(customer)
    await session.flush()
    return customer, await session.scalar(select(Service).where(Service.name == "Haircut")), await session.scalar(select(Staff))


async def test_slots_fill_working_hours(session):
    found = await times(session)
    assert found[0] == "10:00" and found[-1] == "17:30" and len(found) == 16
    assert (await times(session, "Bridal Makeup"))[-1] == "16:00"


async def test_closed_days_and_limits(session):
    session.add(Holiday(day=DAY, name="Diwali"))
    await session.flush()
    assert await times(session) == []
    assert await times(session, day=DAY + timedelta(days=60)) == []
    assert await times(session, day=date(2020, 1, 1)) == []


async def test_past_and_short_notice_are_excluded(session):
    (await session.get(BusinessSettings, 1)).min_notice_minutes = 120
    await session.flush()
    found = await times(session, now=at(11))
    assert found[0] == "13:00"


async def test_staff_hours_lunch_break_and_time_off(session):
    member = await session.scalar(select(Staff))
    member.hours = [StaffHours(weekday=DAY.weekday(), start_time=time(9), end_time=time(12)), StaffHours(weekday=DAY.weekday(), start_time=time(14), end_time=time(15))]
    member.time_off = [StaffTimeOff(starts_at=at(10), ends_at=at(11))]
    await session.flush()
    assert await times(session) == ["11:00", "11:30", "14:00", "14:30"]


async def test_only_qualified_staff(session):
    facial = await session.scalar(select(Service).where(Service.name == "Facial"))
    member = await session.scalar(select(Staff))
    member.services = [facial]
    await session.flush()
    assert await times(session, "Haircut") == [] and await times(session, "Facial")


async def test_booking_blocks_time_and_buffer(session):
    (await session.get(BusinessSettings, 1)).buffer_minutes = 15
    customer, service, member = await setup(session)
    await booking.book(session, customer, service, member.id, at(12))
    found = await times(session)
    assert not {"11:30", "12:00", "12:30"} & set(found) and {"11:00", "13:00"} <= set(found)


async def test_invalid_times_are_refused(session):
    customer, service, member = await setup(session)
    for moment in (at(8), at(12, 7), at(17, 45), datetime.now(UTC) - timedelta(days=1)):
        with pytest.raises(SlotUnavailable):
            await booking.book(session, customer, service, member.id, moment)


async def test_simultaneous_bookings_have_one_winner():
    async def attempt(number):
        async with SessionLocal() as session:
            customer, service, member = await setup(session, phone=f"91222222{number:03}")
            try:
                await booking.book(session, customer, service, member.id, at(15))
                await session.commit()
                return True
            except SlotUnavailable:
                return False
    results = await asyncio.gather(*(attempt(i) for i in range(12)))
    assert results.count(True) == 1
    async with SessionLocal() as session:
        assert await session.scalar(select(func.count()).select_from(Appointment)) == 1


async def test_reschedule_cancel_and_reminders(session):
    customer, service, member = await setup(session)
    appointment = await booking.book(session, customer, service, member.id, at(12))
    assert await session.scalar(select(func.count()).select_from(Reminder)) == 2
    await booking.reschedule(session, appointment, member.id, at(12, 30))  # overlaps nothing but itself
    assert appointment.starts_at == at(12, 30)
    assert await session.scalar(select(func.min(Reminder.due_at))) == at(12, 30) - timedelta(hours=24)
    other = await booking.book(session, customer, service, member.id, at(14))
    with pytest.raises(SlotUnavailable):
        await booking.reschedule(session, other, member.id, at(12, 30))
    await booking.cancel(session, appointment)
    assert "12:30" in await times(session)


async def test_daylight_saving_change(session):
    business = await session.get(BusinessSettings, 1)
    business.timezone, business.max_advance_days = "Europe/London", 365
    zone = ZoneInfo("Europe/London")
    year = datetime.now(zone).year + 1
    change = max(date(year, 3, d) for d in range(25, 32) if date(year, 3, d).weekday() == 6)
    await session.flush()
    service = await session.scalar(select(Service).where(Service.name == "Haircut"))
    now = datetime.combine(change - timedelta(days=5), time(9), UTC)
    slots = await find_slots(session, service, change - timedelta(days=1), change, now=now)
    first = {}
    for slot in slots:
        first.setdefault(slot.start.astimezone(zone).date(), slot.start)
    assert [m.hour for m in first.values()] == [10, 9]  # 10:00 local on both days


async def test_google_events_block_and_failures_are_not_free(session, monkeypatch):
    async def busy(*args):
        return [(at(10), at(16))]
    monkeypatch.setattr(google_calendar, "busy_times", busy)
    assert await times(session) == ["16:00", "16:30", "17:00", "17:30"]

    async def broken(*args):
        raise CalendarError("offline")
    monkeypatch.setattr(google_calendar, "busy_times", broken)
    with pytest.raises(CalendarError):
        await times(session)


async def test_no_hours_means_no_slots(session):
    for row in await session.scalars(select(WorkingHours)):
        await session.delete(row)
    await session.flush()
    assert await times(session) == []
