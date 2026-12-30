"""Lead Capture Agent: keeps customer details and one open enquiry per customer up to date."""
import re

from sqlalchemy import select

from app.agents.context import Turn
from app.agents.conversation import resolve_service
from app.models import Lead

OPEN = ("new", "contacted", "qualified")
INTERESTED = {"services", "pricing", "book", "check_availability", "question"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
NOT_A_NAME = re.compile(r"\d|[?@/]|\b(what|when|where|how|price|book|cancel|yes|no|ok|hello|hi|kya|kab|kitna|nahi|haan)\b", re.I)


def plausible_name(message: str) -> str | None:
    """Accept a bare reply to 'what is your name?'."""
    cleaned = re.sub(r"^(?:my name is|i am|i'm|this is|it's|mera naam|naam|name|मेरा नाम)\s*[:-]?\s*|\s+(?:hai|hu|hoon|है|हूँ)$", "",
                     message.strip(), flags=re.I).strip(" .!")
    if cleaned and len(cleaned) <= 60 and len(cleaned.split()) <= 4 and not NOT_A_NAME.search(cleaned):
        return cleaned.title() if cleaned.isascii() and cleaned.islower() else cleaned
    return None


def capture_details(turn: Turn) -> None:
    found = turn.understanding
    if name := plausible_name(found.get("name") or ""):
        turn.customer.name = name
    if email := EMAIL.search(found.get("email") or turn.text):
        turn.customer.email = email[0]


async def run(turn: Turn) -> None:
    found = turn.understanding
    capture_details(turn)
    service = resolve_service(turn) or turn.service(turn.draft.get("service_id"))
    interested = found["intent"] in INTERESTED or turn.attachment or turn.appointment_changed
    lead = await turn.session.scalar(select(Lead).where(Lead.customer_id == turn.customer.id, Lead.status.in_(OPEN)))
    if lead is None and interested:
        lead = Lead(customer=turn.customer, status="new", requirement="", crm_pending=True)
        turn.session.add(lead)
    if lead is None:
        return
    before = (lead.service_id, lead.requirement, lead.preferred_time, lead.budget, lead.status)
    if service:
        lead.service = service
        lead.service_id = service.id
    requirement = found.get("requirement") or (turn.text if found["intent"] in ("question", "pricing") else "")
    if requirement and requirement.lower() not in lead.requirement.lower() and len(lead.requirement) < 1500:
        lead.requirement = f"{lead.requirement}\n{requirement[:300]}".strip()
    if found.get("date") or found.get("time") or found.get("day_part"):
        lead.preferred_time = " ".join(filter(None, [found.get("date"), found.get("time") or found.get("day_part")]))
    lead.budget = (found.get("budget") or lead.budget or "")[:100]
    if turn.appointment_changed:
        lead.status = "qualified"
    if before != (lead.service_id, lead.requirement, lead.preferred_time, lead.budget, lead.status):
        lead.crm_pending, lead.crm_attempts = True, 0

    # Ask for a name once, only after actually helping, and never in the middle of a booking.
    idle = not turn.draft.get("flow") and not turn.draft.get("awaiting")
    if (found["intent"] in ("services", "pricing", "question") and idle and not turn.customer.name
            and not turn.draft.get("asked_name") and turn.replies and not turn.handoff_reason):
        turn.draft["asked_name"], turn.draft["awaiting"] = True, "lead_name"
        turn.say("ask_lead_name")
