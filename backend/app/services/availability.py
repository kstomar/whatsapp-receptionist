"""The only source of appointment availability."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment, BusinessSettings, Holiday, Service, Staff, WorkingHours
from app.services import google_calendar
from app.services.settings import get_business

Interval = tuple[datetime, datetime]


@dataclass(frozen=True)
class Slot:
    staff_id: int
    staff_name: str
    start: datetime
    end: datetime


def duration_of(service: Service, business: BusinessSettings) -> timedelta:
    return timedelta(minutes=service.duration_minutes or business.default_duration_minutes)


async def staff_for(session: AsyncSession, service: Service, staff_id: int | None = None) -> list[Staff]:
    query = select(Staff).where(Staff.is_active).order_by(Staff.id)
    if staff_id:
        query = query.where(Staff.id == staff_id)
    members = list(await session.scalars(query))
    # Staff with no assigned services can perform any service.
    return [m for m in members if not m.services or any(s.id == service.id for s in m.services)]


async def find_slots(session: AsyncSession, service: Service, first: date, last: date, *, staff_id: int | None = None,
                     exclude_appointment: int | None = None, now: datetime | None = None) -> list[Slot]:
    """Every bookable slot between two local dates, inclusive. Raises CalendarError if Google is unreachable."""
    business = await get_business(session)
    zone = ZoneInfo(business.timezone)
    now = now or datetime.now(UTC)
    today = now.astimezone(zone).date()
    first, last = max(first, today), min(last, today + timedelta(days=business.max_advance_days))
    if first > last or not service.is_active or not service.is_bookable:
        return []
    hours: dict[int, list[tuple[time, time]]] = {}
    for row in await session.scalars(select(WorkingHours).order_by(WorkingHours.start_time)):
        hours.setdefault(row.weekday, []).append((row.start_time, row.end_time))
    holidays = set(await session.scalars(select(Holiday.day).where(Holiday.day.between(first, last))))
    window = (datetime.combine(first, time(), zone), datetime.combine(last + timedelta(days=1), time(), zone))
    earliest = now + timedelta(minutes=business.min_notice_minutes)
    length, buffer = duration_of(service, business), timedelta(minutes=business.buffer_minutes)
    step = timedelta(minutes=max(5, business.slot_step_minutes))

    slots: list[Slot] = []
    for member in await staff_for(session, service, staff_id):
        busy = await _busy(session, business, member, window, exclude_appointment)
        own: dict[int, list[tuple[time, time]]] = {}
        for row in member.hours:
            own.setdefault(row.weekday, []).append((row.start_time, row.end_time))
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            if day in holidays:
                continue
            for opens, closes in hours.get(day.weekday(), []):
                for starts, ends in own.get(day.weekday(), []) if own else [(opens, closes)]:
                    begin, finish = max(opens, starts), min(closes, ends)
                    if begin >= finish:
                        continue
                    cursor = datetime.combine(day, begin, zone).astimezone(UTC)
                    limit = datetime.combine(day, finish, zone).astimezone(UTC)
                    while cursor + length <= limit:
                        end = cursor + length
                        if cursor >= earliest and not any(b < end + buffer and cursor < e for b, e in busy):
                            slots.append(Slot(member.id, member.name, cursor, end))
                        cursor += step
    return sorted(slots, key=lambda slot: (slot.start, slot.staff_id))


async def _busy(session: AsyncSession, business: BusinessSettings, member: Staff, window: Interval,
                exclude_appointment: int | None) -> list[Interval]:
    query = select(Appointment.starts_at, Appointment.blocked_until).where(
        Appointment.staff_id == member.id, Appointment.status == "booked",
        Appointment.starts_at < window[1], Appointment.blocked_until > window[0])
    if exclude_appointment:
        query = query.where(Appointment.id != exclude_appointment)
    busy: list[Interval] = [(row[0], row[1]) for row in await session.execute(query)]
    busy += [(row.starts_at, row.ends_at) for row in member.time_off]
    return busy + await google_calendar.busy_times(session, business, member, *window)


def one_per_time(slots: list[Slot]) -> list[Slot]:
    """Customers choose a time; the first free staff member takes it."""
    seen: dict[datetime, Slot] = {}
    for slot in slots:
        seen.setdefault(slot.start, slot)
    return list(seen.values())
