"""Appointment Booking Agent: a deterministic state machine.

The model only supplies details such as a date. Which slots exist, what is read back, and whether
anything is booked is decided here, and only an explicit yes to a stored proposal changes the calendar.
"""
import re
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.agents import lead
from app.agents.context import Reply, Turn
from app.agents.conversation import resolve_service
from app.agents.intent import is_no, is_yes
from app.models import Appointment
from app.services import availability, booking
from app.services.availability import Slot
from app.services.booking import SlotUnavailable
from app.services.dates import DAY_PARTS, parse_day_part
from app.services.google_calendar import CalendarError
from app.services.i18n import clock, t, when
from app.services.settings import price_label

INTENTS = {"book", "check_availability", "reschedule", "cancel", "my_appointments"}
FLOWS = {"book": "book", "check_availability": "book", "reschedule": "reschedule", "cancel": "cancel"}
PROPOSAL_LIFETIME = timedelta(minutes=60)
MAX_ROWS = 9
MENTIONS_BOOKING = re.compile(r"appointment|booking|अपॉइंटमेंट|बुकिंग", re.I)


async def run(turn: Turn) -> None:
    try:
        await _run(turn)
    except CalendarError:
        turn.replies = [Reply(t("availability_unknown", turn.language))]
        turn.handoff_reason = "calendar_unavailable"


async def _run(turn: Turn) -> None:
    draft, intent = turn.draft, turn.understanding["intent"]
    lead.capture_details(turn)
    if draft.get("pending") or turn.choice.startswith(("confirm:", "decline:")):
        if await _answer_proposal(turn):
            return
    if intent == "my_appointments":
        return await _list_appointments(turn)
    if intent == "cancel" and draft.get("flow") in ("book", "reschedule") and not MENTIONS_BOOKING.search(turn.text):
        _finish(turn)
        turn.say("declined")
        return
    if intent in FLOWS and draft.get("flow") != FLOWS[intent] and not (
            intent == "check_availability" and draft.get("flow") == "reschedule"):
        _finish(turn)
        draft["flow"] = FLOWS[intent]
    draft.setdefault("flow", "book")
    await _merge_details(turn)

    appointment = None
    if draft["flow"] in ("reschedule", "cancel"):
        appointment = await _pick_appointment(turn)
        if appointment is None:
            return
        if draft["flow"] == "cancel":
            return _propose(turn, "cancel", appointment=appointment)
        draft["service_id"] = appointment.service_id

    bookable = [s for s in turn.services if s.is_bookable]
    service = turn.service(draft.get("service_id"))
    if service is None and len(bookable) == 1:
        service = bookable[0]
        draft["service_id"] = service.id
    if service is None or not service.is_bookable:
        if not bookable or service is not None:
            _finish(turn)
            turn.say("no_services")
            turn.handoff_reason = "booking_not_configured"
            return
        draft["awaiting"] = "service"
        turn.replies.append(Reply(t("ask_service", turn.language), "list", [
            {"id": f"service:{s.id}", "title": s.name, "description": price_label(s, turn.business.currency, turn.language)}
            for s in bookable[:MAX_ROWS + 1]]))
        return

    slot = await _choose_slot(turn, service, appointment)
    if slot is None:
        return
    if draft["flow"] == "book" and not turn.customer.name:
        if draft.get("awaiting") == "name" and (name := lead.plausible_name(turn.text)):
            turn.customer.name = name
        else:
            draft["awaiting"] = "name"
            turn.say("ask_name")
            return
    _propose(turn, draft["flow"], service=service, slot=slot, appointment=appointment)


def _finish(turn: Turn) -> None:
    asked = turn.draft.get("asked_name")
    turn.draft.clear()
    if asked:
        turn.draft["asked_name"] = True


async def _merge_details(turn: Turn) -> None:
    draft, found = turn.draft, turn.understanding
    if turn.choice.startswith("service:"):
        draft["service_id"] = int(turn.choice.split(":")[1])
    elif turn.choice.startswith("slot:"):
        _, staff_id, start = turn.choice.split(":", 2)
        draft["slot"] = {"staff_id": int(staff_id), "start": start}
    elif turn.choice.startswith("appointment:"):
        draft["appointment_id"] = int(turn.choice.split(":")[1])
    if draft["flow"] == "book" and (service := resolve_service(turn)) and service.id != draft.get("service_id"):
        draft["service_id"] = service.id
        draft.pop("slot", None)
    if turn.choice:
        return
    for member in await availability.staff_for(turn.session, turn.service(draft.get("service_id")) or _any(turn)) if turn.services else []:
        words = [w for w in re.findall(r"\w{3,}", member.name.lower()) if w not in ("main", "calendar", "doctor", "staff")]
        if words and any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", turn.text.lower()) for w in words):
            draft["staff_id"] = member.id
    if found.get("date"):
        draft["date"] = found["date"]
        draft.pop("time", None)
        draft.pop("day_part", None)
        draft.pop("slot", None)
    if found.get("time"):
        draft["time"] = found["time"]
        draft.pop("slot", None)
    elif bare := re.fullmatch(r"\s*(\d{1,2})\s*", turn.text):  # "5" after a list of times
        hour = int(bare[1]) % 12
        match = [o for o in draft.get("offered", []) if _local(turn, o["start"]).hour % 12 == hour and _local(turn, o["start"]).minute == 0]
        if len(match) == 1:
            draft["slot"] = match[0]
    if part := found.get("day_part") or parse_day_part(turn.text):
        if part in DAY_PARTS and not found.get("time"):
            draft["day_part"] = part


def _any(turn: Turn):
    return turn.services[0]


def _local(turn: Turn, iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(ZoneInfo(turn.business.timezone))


async def _choose_slot(turn: Turn, service, appointment: Appointment | None) -> Slot | None:
    """Return a slot verified as free now, or offer real alternatives and return None."""
    draft, business = turn.draft, turn.business
    zone = ZoneInfo(business.timezone)
    today = datetime.now(zone).date()
    horizon = today + timedelta(days=business.max_advance_days)
    exclude = appointment.id if appointment else None

    async def slots(first: date, last: date, staff_id=draft.get("staff_id")) -> list[Slot]:
        return await availability.find_slots(turn.session, service, first, last, staff_id=staff_id, exclude_appointment=exclude)

    if chosen := draft.get("slot"):
        start = datetime.fromisoformat(chosen["start"])
        day = start.astimezone(zone).date()
        for slot in await slots(day, day, chosen["staff_id"]):
            if slot.start == start:
                return slot
        draft.pop("slot")
        turn.say("slot_not_free", when=when(start, business.timezone, turn.language))
        return await _offer(turn, service, await slots(day, horizon), day)

    wanted_day = _valid_date(draft.get("date"))
    wanted_time = _valid_time(draft.get("time"))
    first = wanted_day or today
    found = availability.one_per_time(await slots(first, wanted_day or horizon)) if first <= horizon else []
    if wanted_time:
        offered = {o["start"] for o in draft.get("offered", [])}
        matches = [s for s in found if s.start.astimezone(zone).time().replace(tzinfo=None) == wanted_time]
        matches.sort(key=lambda s: s.start.isoformat() not in offered)  # prefer a time just shown to the customer
        if matches:
            draft["slot"] = {"staff_id": matches[0].staff_id, "start": matches[0].start.isoformat()}
            return matches[0]
        asked = datetime.combine(wanted_day, wanted_time, zone) if wanted_day else None
        turn.say("slot_not_free", when=when(asked, business.timezone, turn.language) if asked else clock(wanted_time))
        draft.pop("time")
    elif wanted_day and not found:
        label = when(datetime.combine(wanted_day, time(), zone), business.timezone, turn.language).split(",")[0]
        turn.say("slot_not_free", when=label)
    if not found:
        found = availability.one_per_time(await slots(max(first, today) if first <= horizon else today, horizon))
    return await _offer(turn, service, found, wanted_day)


async def _offer(turn: Turn, service, found: list[Slot], day: date | None) -> None:
    draft, zone = turn.draft, ZoneInfo(turn.business.timezone)
    found = availability.one_per_time(found)
    if part := draft.get("day_part"):
        low, high = DAY_PARTS[part]
        found = [s for s in found if low <= s.start.astimezone(zone).hour < high] or found
    if not found:
        _finish(turn)
        draft["awaiting"] = "handoff_offer"
        turn.replies.append(Reply(t("no_slots", turn.language, service=service.name), "buttons", [
            {"id": "human:yes", "title": t("yes", turn.language).split(",")[0]}, {"id": "human:no", "title": t("no", turn.language)}]))
        return None
    by_day: dict[date, list[Slot]] = {}
    for slot in found:
        by_day.setdefault(slot.start.astimezone(zone).date(), []).append(slot)
    if day in by_day:
        shown = _spread(by_day[day], MAX_ROWS)
    else:
        shown = [s for slots in list(by_day.values())[:3] for s in _spread(slots, 3)]
    draft["offered"] = [{"staff_id": s.staff_id, "start": s.start.isoformat()} for s in shown]
    draft["awaiting"] = "slot"
    labels = [when(s.start, turn.business.timezone, turn.language) for s in shown]
    body = "\n".join([t("choose_slot", turn.language, service=service.name), *(f"• {label}" for label in labels), "",
                      t("choose_slot_hint", turn.language)])
    turn.replies.append(Reply(body, "list", [
        {"id": f"slot:{s.staff_id}:{s.start.isoformat()}", "title": label, "description": ""}
        for s, label in zip(shown, labels, strict=True)]))
    return None


def _spread(slots: list[Slot], count: int) -> list[Slot]:
    """Evenly spaced picks, so a customer sees the whole day and not only the morning."""
    if len(slots) <= count:
        return slots
    return [slots[round(i * (len(slots) - 1) / (count - 1))] for i in range(count)]


def _valid_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _valid_time(value: str | None) -> time | None:
    try:
        return time.fromisoformat(value) if value else None
    except ValueError:
        return None


async def _pick_appointment(turn: Turn) -> Appointment | None:
    found = await booking.upcoming(turn.session, turn.customer.id)
    if not found:
        _finish(turn)
        turn.say("no_appointments")
        return None
    chosen = next((a for a in found if a.id == turn.draft.get("appointment_id")), None)
    if chosen is None and len(found) > 1 and turn.draft.get("date"):
        zone = ZoneInfo(turn.business.timezone)
        same_day = [a for a in found if a.starts_at.astimezone(zone).date().isoformat() == turn.draft["date"]]
        if len(same_day) == 1:
            chosen = same_day[0]
            turn.draft.pop("date")  # it named the old appointment, not the new day
    if chosen is None and len(found) == 1:
        chosen = found[0]
    if chosen is None:
        turn.draft["awaiting"] = "appointment"
        turn.replies.append(Reply(t("which_appointment", turn.language), "list", [
            {"id": f"appointment:{a.id}", "title": when(a.starts_at, turn.business.timezone, turn.language),
             "description": a.service.name} for a in found[:MAX_ROWS + 1]]))
        return None
    turn.draft["appointment_id"] = chosen.id
    return chosen


async def _list_appointments(turn: Turn) -> None:
    found = await booking.upcoming(turn.session, turn.customer.id)
    if not found:
        turn.say("no_appointments")
        return
    lines = [f"• {a.service.name}: {when(a.starts_at, turn.business.timezone, turn.language)}" for a in found]
    turn.replies.append(Reply("\n".join([t("your_appointments", turn.language), *lines])))


def _details(turn: Turn, service, start: datetime, staff_name: str) -> str:
    language = turn.language
    lines = [(t("service", language), service.name), (t("time", language), when(start, turn.business.timezone, language))]
    if staff_name and staff_name != "Main calendar":
        lines.append((t("with", language), staff_name))
    if turn.customer.name:
        lines.append((t("name", language), turn.customer.name))
    lines.append((t("price", language), price_label(service, turn.business.currency, language)))
    return "\n".join(f"{label}: {value}" for label, value in lines)


def _propose(turn: Turn, kind: str, *, service=None, slot: Slot | None = None, appointment: Appointment | None = None) -> None:
    proposal = {"id": uuid4().hex[:12], "kind": kind, "expires_at": (datetime.now(UTC) + PROPOSAL_LIFETIME).isoformat()}
    language, business = turn.language, turn.business
    if kind == "cancel":
        body = f"{t('confirm_cancel', language)}\n\n{appointment.service.name}: {when(appointment.starts_at, business.timezone, language)}"
        proposal["appointment_id"] = appointment.id
    else:
        proposal |= {"service_id": service.id, "staff_id": slot.staff_id, "start": slot.start.isoformat()}
        heading = t("confirm_book", language)
        if kind == "reschedule":
            proposal["appointment_id"] = appointment.id
            heading = t("confirm_reschedule", language, old=when(appointment.starts_at, business.timezone, language))
        body = f"{heading}\n\n{_details(turn, service, slot.start, slot.staff_name)}"
    turn.draft["pending"], turn.draft["awaiting"] = proposal, "confirm"
    turn.replies.append(Reply(body, "buttons", [
        {"id": f"confirm:{proposal['id']}", "title": t("yes", language)}, {"id": f"decline:{proposal['id']}", "title": t("no", language)}]))


async def _answer_proposal(turn: Turn) -> bool:
    """Handle a reply to a proposal. False means: carry on, the customer changed something."""
    draft, found, pending = turn.draft, turn.understanding, turn.draft.get("pending")
    if turn.choice.startswith(("confirm:", "decline:")):
        action, proposal_id = turn.choice.split(":", 1)
        if not pending or pending["id"] != proposal_id:  # a button from an older message
            turn.say("expired")
            if not pending:
                return True
            draft.pop("pending")
            return False
        yes, no = action == "confirm", action == "decline"
    elif turn.choice:
        draft.pop("pending")
        return False
    else:
        cancelling = pending["kind"] == "cancel"
        yes, no = is_yes(turn.text, cancelling=cancelling), is_no(turn.text, cancelling=cancelling)
    changed = not turn.choice and any(found.get(k) for k in ("date", "time", "day_part", "service"))
    if changed and pending["kind"] != "cancel" and _still_same(turn, pending):
        changed = False  # "yes, tomorrow 5 pm" repeats the proposal
    if yes and not changed:
        if datetime.fromisoformat(pending["expires_at"]) < datetime.now(UTC):
            turn.say("expired")
            draft.pop("pending")
            return False  # check the time again and propose afresh
        await _execute(turn, pending)
        return True
    if changed or found["intent"] in INTENTS - {"book", "cancel"} and found["intent"] != pending["kind"]:
        draft.pop("pending")
        return False
    if no:
        draft.pop("pending")
        draft.pop("slot", None)
        draft.pop("time", None)
        if pending["kind"] == "cancel":
            _finish(turn)
        else:
            draft["awaiting"] = "slot"
        turn.say("declined")
        return True
    if found["intent"] == "cancel" and pending["kind"] != "cancel":
        draft.pop("pending")
        return False
    draft.pop("pending")
    return False  # unclear: verify and ask the same question again


def _still_same(turn: Turn, pending: dict) -> bool:
    start, found = _local(turn, pending["start"]), turn.understanding
    service = resolve_service(turn)
    return ((not found.get("date") or found["date"] == start.date().isoformat())
            and (not found.get("time") or found["time"] == f"{start:%H:%M}")
            and (not found.get("service") or (service is not None and service.id == pending["service_id"])))


async def _execute(turn: Turn, pending: dict) -> None:
    session, language, kind = turn.session, turn.language, pending["kind"]
    try:
        if kind == "book":
            service = turn.service(pending["service_id"])
            if service is None:
                raise SlotUnavailable
            appointment = await booking.book(session, turn.customer, service, pending["staff_id"], datetime.fromisoformat(pending["start"]))
        else:
            appointment = await session.get(Appointment, pending["appointment_id"], with_for_update={"of": Appointment})
            if appointment is None or appointment.customer_id != turn.customer.id or appointment.status != "booked":
                _finish(turn)
                turn.say("no_appointments")
                return
            if kind == "cancel":
                await booking.cancel(session, appointment)
            else:
                await booking.reschedule(session, appointment, pending["staff_id"], datetime.fromisoformat(pending["start"]))
    except SlotUnavailable:
        turn.say("just_taken")
        for key in ("pending", "slot", "time"):
            turn.draft.pop(key, None)
        service = turn.service(pending["service_id"])
        if service is None:
            _finish(turn)
            return
        original = await session.get(Appointment, pending["appointment_id"]) if kind == "reschedule" else None
        await _choose_slot(turn, service, original)
        return
    turn.appointment_changed = kind == "book"
    _finish(turn)
    if kind == "cancel":
        turn.say("cancelled")
        return
    turn.replies.append(Reply(f"{t('booked' if kind == 'book' else 'rescheduled', language)}\n\n"
                              f"{_details(turn, appointment.service, appointment.starts_at, appointment.staff.name)}"))
    if turn.customer.opt_in_status == "unknown" and turn.business.reminder_hours:
        turn.draft["awaiting"] = "opt_in"
        turn.replies.append(Reply(t("ask_reminder", language), "buttons", [
            {"id": "optin:yes", "title": t("yes", language).split(",")[0]}, {"id": "optin:no", "title": t("no", language)}]))
