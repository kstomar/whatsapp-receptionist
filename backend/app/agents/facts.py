"""Verified business facts, as text. Used in prompts, as fallback answers and by the offline mock."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BusinessSettings, Holiday, Service, WorkingHours
from app.services.i18n import DAYS, clock, t
from app.services.settings import local_now, price_label


def services_text(services: list[Service], business: BusinessSettings, language: str, only: Service | None = None) -> str:
    lines = []
    for service in [only] if only else services[:20]:
        minutes = service.duration_minutes or business.default_duration_minutes
        detail = f" ({minutes} min)" if service.is_bookable else ""
        about = f"\n  {service.description}" if service.description and only else ""
        lines.append(f"• {service.name}{detail}: {price_label(service, business.currency, language)}{about}")
    return "\n".join(lines) if only else "\n".join([t("our_services", language), *lines])


async def hours_text(session: AsyncSession, business: BusinessSettings, language: str) -> str:
    days: dict[int, list[str]] = {}
    for row in await session.scalars(select(WorkingHours).order_by(WorkingHours.weekday, WorkingHours.start_time)):
        days.setdefault(row.weekday, []).append(f"{clock(row.start_time)} – {clock(row.end_time)}")
    if not days:
        return ""
    names = DAYS.get(language, DAYS["en"])
    lines = [t("our_hours", language)] + [f"{names[i]}: {', '.join(days.get(i, [t('closed', language)]))}" for i in range(7)]
    today = local_now(business).date()
    holidays = list(await session.scalars(select(Holiday).where(
        Holiday.day.between(today, today + timedelta(days=30))).order_by(Holiday.day)))
    if holidays:
        lines += [t("holidays", language)] + [f"{h.day.day} {h.day:%b}: {h.name or t('closed', language)}" for h in holidays]
    return "\n".join(lines)


def location_text(business: BusinessSettings, language: str) -> str:
    if not business.address and not business.maps_url:
        return ""
    return "\n".join(filter(None, [t("our_address", language), business.address, business.maps_url]))


async def is_open(session: AsyncSession, business: BusinessSettings) -> bool:
    now = local_now(business)
    if await session.scalar(select(Holiday.id).where(Holiday.day == now.date())):
        return False
    return bool(await session.scalar(select(WorkingHours.id).where(
        WorkingHours.weekday == now.weekday(), WorkingHours.start_time <= now.time().replace(tzinfo=None),
        WorkingHours.end_time > now.time().replace(tzinfo=None)).limit(1)))
