"""Everything the owner configures about the business. Staff logins can read it but not change it."""
from datetime import date, time
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import available_timezones

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Session, apply, as_dict, find, owner_only
from app.models import Faq, Holiday, Service, Staff, StaffHours, StaffTimeOff, WorkingHours
from app.queue import enqueue
from app.services import files
from app.services.knowledge import sync_faq
from app.services.settings import get_business

router = APIRouter(tags=["business"])
Owner = [Depends(owner_only)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Language = Literal["en", "hi", "hinglish"]


class BusinessUpdate(BaseModel):
    name: Name | None = None
    description: Text | None = None
    business_type: Literal["general", "medical"] | None = None
    address: Text | None = None
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    maps_url: Text | None = None
    phone: Text | None = None
    email: Text | None = None
    website: Text | None = None
    timezone: str | None = None
    currency: str | None = Field(None, pattern="^[A-Z]{3}$")
    tone: Text | None = None
    greeting: Text | None = None
    languages: list[Language] | None = Field(None, min_length=1)
    default_language: Language | None = None
    ai_enabled: bool | None = None
    default_duration_minutes: int | None = Field(None, ge=5, le=720)
    slot_step_minutes: int | None = Field(None, ge=5, le=720)
    buffer_minutes: int | None = Field(None, ge=0, le=240)
    min_notice_minutes: int | None = Field(None, ge=0, le=43200)
    max_advance_days: int | None = Field(None, ge=1, le=365)
    reminder_hours: list[Annotated[int, Field(ge=1, le=168)]] | None = Field(None, max_length=5)
    reminder_template: str | None = Field(None, max_length=512)
    escalation_keywords: list[Name] | None = Field(None, max_length=100)
    escalate_on_complaint: bool | None = None
    max_failed_answers: int | None = Field(None, ge=1, le=10)
    hourly_message_limit: int | None = Field(None, ge=5, le=1000)
    emergency_number: str | None = Field(None, min_length=2, max_length=30)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        if value is not None and value not in available_timezones():
            raise ValueError("Unknown time zone")
        return value


class Hours(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def ordered(self):
        if self.end_time <= self.start_time:
            raise ValueError("Closing time must be after opening time")
        return self


class HolidayIn(BaseModel):
    day: date
    name: str = Field("", max_length=200)


class ServiceIn(BaseModel):
    name: Name
    description: Text = ""
    aliases: list[Name] = Field(default_factory=list, max_length=20)
    price_type: Literal["fixed", "from", "range", "free", "on_request"] = "on_request"
    price_min: Decimal | None = Field(None, ge=0, le=1_000_000_000)
    price_max: Decimal | None = Field(None, ge=0, le=1_000_000_000)
    price_approved: bool = False
    duration_minutes: int | None = Field(None, ge=5, le=720)
    is_bookable: bool = True
    is_active: bool = True

    @model_validator(mode="after")
    def complete_price(self):
        if self.price_type in ("fixed", "from", "range") and self.price_min is None:
            raise ValueError("Enter a price")
        if self.price_type == "range" and (self.price_max is None or self.price_max < self.price_min):
            raise ValueError("The highest price must not be below the lowest")
        return self


class TimeOff(BaseModel):
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    reason: str = Field("", max_length=200)

    @model_validator(mode="after")
    def ordered(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("The end must be after the start")
        return self


class StaffIn(BaseModel):
    name: Name
    title: str = Field("", max_length=200)
    is_active: bool = True
    google_calendar_id: str = Field("", max_length=300)
    service_ids: list[int] = Field(default_factory=list)
    hours: list[Hours] = Field(default_factory=list, max_length=50)
    time_off: list[TimeOff] = Field(default_factory=list, max_length=200)


class FaqIn(BaseModel):
    question: Name
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    is_active: bool = True


def check_overlaps(hours: list[Hours]) -> None:
    ordered = sorted(hours, key=lambda h: (h.weekday, h.start_time))
    if any(a.weekday == b.weekday and b.start_time < a.end_time for a, b in zip(ordered, ordered[1:], strict=False)):
        raise HTTPException(422, "Working hours on the same day must not overlap")


@router.get("/business")
async def business(user: CurrentUser, session: Session):
    record = await get_business(session)
    return as_dict(record, "logo_path", has_logo=bool(record.logo_path))


@router.patch("/business", dependencies=Owner)
async def update_business(data: BusinessUpdate, session: Session):
    record = await get_business(session)
    values = data.model_dump(exclude_unset=True)
    if any(v is None for k, v in values.items() if k not in ("latitude", "longitude")):
        raise HTTPException(422, "Only latitude and longitude can be empty")
    apply(record, data)
    if record.default_language not in record.languages:
        raise HTTPException(422, "The default language must be one of the supported languages")
    await session.commit()
    return as_dict(record, "logo_path", has_logo=bool(record.logo_path))


@router.put("/business/logo", dependencies=Owner, status_code=204)
async def upload_logo(file: UploadFile, session: Session):
    data = await file.read(2_000_001)
    kinds = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp"}
    mime = next((m for magic, m in kinds.items() if data.startswith(magic)), None)
    if mime is None or len(data) > 2_000_000:
        raise HTTPException(422, "Use a PNG, JPEG or WebP image up to 2 MB")
    record = await get_business(session)
    previous, record.logo_path = record.logo_path, files.save(data, mime, "logo")
    await session.commit()
    files.remove(previous)


@router.get("/business/logo")
async def logo(user: CurrentUser, session: Session):
    record = await get_business(session)
    if not record.logo_path or not files.resolve(record.logo_path).is_file():
        raise HTTPException(404, "No logo")
    return FileResponse(files.resolve(record.logo_path), headers={"X-Content-Type-Options": "nosniff"})


@router.get("/hours")
async def hours(user: CurrentUser, session: Session):
    return [as_dict(h, "id") for h in await session.scalars(select(WorkingHours).order_by(WorkingHours.weekday, WorkingHours.start_time))]


@router.put("/hours", dependencies=Owner)
async def replace_hours(data: list[Hours], user: CurrentUser, session: Session):
    check_overlaps(data)
    await session.execute(delete(WorkingHours))
    session.add_all(WorkingHours(**h.model_dump()) for h in data)
    await session.commit()
    return await hours(user, session)


@router.get("/holidays")
async def holidays(user: CurrentUser, session: Session):
    return [as_dict(h) for h in await session.scalars(select(Holiday).order_by(Holiday.day))]


@router.post("/holidays", dependencies=Owner, status_code=201)
async def add_holiday(data: HolidayIn, session: Session):
    if await session.scalar(select(Holiday.id).where(Holiday.day == data.day)):
        raise HTTPException(409, "This day is already a holiday")
    record = Holiday(**data.model_dump())
    session.add(record)
    await session.commit()
    return as_dict(record)


@router.delete("/holidays/{holiday_id}", dependencies=Owner, status_code=204)
async def remove_holiday(holiday_id: int, session: Session):
    await session.delete(await find(session, Holiday, holiday_id))
    await session.commit()


async def _commit_unique(session, message: str) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, message) from None


@router.get("/services")
async def services(user: CurrentUser, session: Session):
    return [as_dict(s) for s in await session.scalars(select(Service).order_by(Service.is_active.desc(), Service.id))]


@router.post("/services", dependencies=Owner, status_code=201)
async def add_service(data: ServiceIn, session: Session):
    record = Service(**data.model_dump())
    session.add(record)
    await _commit_unique(session, "A service with this name already exists")
    return as_dict(record)


@router.put("/services/{service_id}", dependencies=Owner)
async def update_service(service_id: int, data: ServiceIn, session: Session):
    record = await find(session, Service, service_id)
    for name, value in data.model_dump().items():
        setattr(record, name, value)
    await _commit_unique(session, "A service with this name already exists")
    return as_dict(record)


@router.delete("/services/{service_id}", dependencies=Owner, status_code=204)
async def remove_service(service_id: int, session: Session):
    await session.delete(await find(session, Service, service_id))
    await _commit_unique(session, "This service has appointments. Turn it off instead of deleting it.")


def staff_dict(s: Staff) -> dict:
    return as_dict(s, service_ids=[x.id for x in s.services], hours=[as_dict(h, "id", "staff_id") for h in s.hours],
                   time_off=[as_dict(x, "id", "staff_id") for x in s.time_off])


@router.get("/staff")
async def staff(user: CurrentUser, session: Session):
    return [staff_dict(s) for s in await session.scalars(select(Staff).order_by(Staff.id))]


async def _fill_staff(session, record: Staff, data: StaffIn) -> None:
    check_overlaps(data.hours)
    for name in ("name", "title", "is_active", "google_calendar_id"):
        setattr(record, name, getattr(data, name))
    record.services = list(await session.scalars(select(Service).where(Service.id.in_(data.service_ids))))
    record.hours = [StaffHours(**h.model_dump()) for h in data.hours]
    record.time_off = [StaffTimeOff(**x.model_dump()) for x in data.time_off]


@router.post("/staff", dependencies=Owner, status_code=201)
async def add_staff(data: StaffIn, session: Session):
    record = Staff(name=data.name)
    await _fill_staff(session, record, data)
    session.add(record)
    await session.commit()
    return staff_dict(record)


@router.put("/staff/{staff_id}", dependencies=Owner)
async def update_staff(staff_id: int, data: StaffIn, session: Session):
    record = await find(session, Staff, staff_id)
    await _fill_staff(session, record, data)
    await session.commit()
    return staff_dict(record)


@router.delete("/staff/{staff_id}", dependencies=Owner, status_code=204)
async def remove_staff(staff_id: int, session: Session):
    await session.delete(await find(session, Staff, staff_id))
    await _commit_unique(session, "This person has appointments. Turn them off instead of deleting them.")


@router.get("/faqs")
async def faqs(user: CurrentUser, session: Session):
    return [as_dict(f) for f in await session.scalars(select(Faq).order_by(Faq.id))]


async def _save_faq(session, record: Faq) -> dict:
    await session.flush()
    source_id = await sync_faq(session, record)
    await session.commit()
    if source_id:
        await enqueue("index_source", source_id)
    return as_dict(record)


@router.post("/faqs", dependencies=Owner, status_code=201)
async def add_faq(data: FaqIn, session: Session):
    record = Faq(**data.model_dump())
    session.add(record)
    return await _save_faq(session, record)


@router.put("/faqs/{faq_id}", dependencies=Owner)
async def update_faq(faq_id: int, data: FaqIn, session: Session):
    record = await find(session, Faq, faq_id)
    apply(record, data)
    return await _save_faq(session, record)


@router.delete("/faqs/{faq_id}", dependencies=Owner, status_code=204)
async def remove_faq(faq_id: int, session: Session):
    record = await find(session, Faq, faq_id)
    await sync_faq(session, record, removed=True)
    await session.delete(record)
    await session.commit()
