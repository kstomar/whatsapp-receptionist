from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from app.db import SessionLocal
from app.models import Appointment, BusinessSettings, Conversation, Customer, Lead, Service, Staff
from app.services import booking, google_calendar
from app.services.google_calendar import CalendarError
from tests.conftest import Chat

ZONE = ZoneInfo("Asia/Kolkata")


async def fetch(query):
    async with SessionLocal() as session:
        return await session.scalar(query)


async def configure(**values):
    async with SessionLocal() as session:
        await session.execute(update(BusinessSettings).values(**values))
        await session.commit()


async def book_haircut(chat, when="tomorrow 5 pm", name="Rahul Sharma"):
    await chat.say(f"I want to book a haircut {when}")
    reply = await chat.say(name)
    assert "Please confirm" in reply, reply
    return await chat.tap(0)


async def test_full_booking(chat):
    reply = await chat.say("I want to book a haircut tomorrow at 5 pm")
    assert "What name" in reply
    reply = await chat.say("Rahul Sharma")
    assert "Please confirm" in reply and "Rahul Sharma" in reply and "5:00 PM" in reply and "₹500" in reply
    assert await fetch(select(func.count()).select_from(Appointment)) == 0
    reply = await chat.say("yes")
    assert "confirmed" in reply and "reminders" in reply
    appointment = await fetch(select(Appointment))
    local = appointment.starts_at.astimezone(ZONE)
    assert local.date() == datetime.now(ZONE).date() + timedelta(days=1) and local.hour == 17
    assert "remind you" in await chat.say("yes")
    assert (await fetch(select(Customer))).opt_in_status == "opted_in"
    lead = await fetch(select(Lead))
    assert lead.status == "qualified" and lead.service.name == "Haircut"


async def test_booking_step_by_step_with_taps(chat):
    await chat.say("I need an appointment")
    assert chat.last[-1]["type"] == "list" and "Haircut" in chat.option(0)["title"]
    reply = await chat.tap(0)
    assert "Available times" in reply and chat.option(0)["id"].startswith("slot:")
    assert "What name" in await chat.tap(1)
    await chat.say("Priya")
    assert "confirmed" in await chat.tap(0)


async def test_hinglish_and_hindi_booking(chat, owner):
    assert "Appointment kis naam" in await chat.say("kal shaam 5 baje haircut ka appointment chahiye")
    assert "confirm karein" in await chat.say("mera naam Amit hai")
    assert "confirm ho gaya" in await chat.say("haan kar do")
    other = Chat(owner, "919800000002")
    assert "किस नाम" in await other.say("कल शाम 4 बजे फेशियल का अपॉइंटमेंट चाहिए")
    assert "कन्फर्म करें" in await other.say("सुनीता वर्मा")
    assert "कन्फर्म हो गया" in await other.say("हाँ")
    assert await fetch(select(func.count()).select_from(Appointment)) == 2


async def test_nothing_is_booked_without_a_clear_yes(chat):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    for message in ("hmm", "ok what about parking?", "maybe later", "who are you"):
        await chat.say(message)
        assert await fetch(select(func.count()).select_from(Appointment)) == 0
    assert "haven't changed" in await chat.say("no")
    await chat.say("yes")
    assert await fetch(select(func.count()).select_from(Appointment)) == 0


async def test_question_during_booking_keeps_the_booking(chat):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    assert "MG Road" in await chat.say("where are you located?")
    assert "confirmed" in await chat.say("yes")


async def test_changing_the_time_at_confirmation(chat):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    stale = chat.option(0)
    assert "4:00 PM" in await chat.say("make it 4 pm")
    assert "expired" in await chat.tap(stale)
    assert await fetch(select(func.count()).select_from(Appointment)) == 0
    assert "confirmed" in await chat.tap(-2)
    assert (await fetch(select(Appointment))).starts_at.astimezone(ZONE).hour == 16


async def test_unavailable_time_offers_real_alternatives(chat):
    reply = await chat.say("book haircut tomorrow 9 pm")
    assert "isn't available" in reply and "Available times" in reply
    assert await fetch(select(func.count()).select_from(Appointment)) == 0


async def test_slot_taken_between_offer_and_confirmation(chat):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    async with SessionLocal() as session:
        rival = Customer(phone="9000000000", name="Rival")
        session.add(rival)
        start = datetime.combine(datetime.now(ZONE).date() + timedelta(days=1), datetime.min.time().replace(hour=17), ZONE)
        await booking.book(session, rival, await session.get(Service, 1), await session.scalar(select(Staff.id)), start)
        await session.commit()
    reply = await chat.say("yes")
    assert "just taken" in reply and "Available times" in reply
    assert await fetch(select(func.count()).select_from(Appointment)) == 1


async def test_reschedule_and_cancel(chat):
    await book_haircut(chat)
    await chat.say("no")
    assert "Haircut" in await chat.say("when is my appointment?")
    reply = await chat.say("please reschedule my appointment to 3 pm tomorrow")
    assert "3:00 PM" in reply and "5:00 PM" in reply
    assert "has been changed" in await chat.say("yes")
    assert (await fetch(select(Appointment))).starts_at.astimezone(ZONE).hour == 15
    assert "Are you sure" in await chat.say("cancel my appointment")
    assert (await fetch(select(Appointment))).status == "booked"
    assert "has been cancelled" in await chat.say("yes")
    assert (await fetch(select(Appointment))).status == "cancelled"
    assert "couldn't find" in await chat.say("cancel my appointment")


async def test_calendar_failure_never_promises_a_time(chat, monkeypatch):
    async def broken(*args):
        raise CalendarError("offline")
    monkeypatch.setattr(google_calendar, "busy_times", broken)
    reply = await chat.say("book haircut tomorrow 5 pm")
    assert "can't check our calendar" in reply and "PM" not in reply
    assert (await fetch(select(Conversation))).mode == "human"


async def test_state_survives_redis_loss(chat):
    from app.queue import get_redis
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    await (await get_redis()).flushdb()
    assert "confirmed" in await chat.say("yes")
