"""WhatsApp simulator: builds genuine Meta webhook payloads, signs them and sends them through the real intake."""
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.api.deps import Session, as_dict, current_user
from app.config import get_config
from app.models import Appointment, Conversation, Customer, Message, Reminder
from app.security import sign
from app.services import files, intake, reminders
from app.services.intake import SIMULATED_PHONE_ID, SIMULATED_SECRET
from app.services.settings import get_integration


async def enabled(session: Session) -> None:
    config = await get_integration(session, "whatsapp")
    if not get_config().enable_simulator or config["mode"] != "simulator":
        raise HTTPException(409, "The simulator is off because WhatsApp is live")


router = APIRouter(prefix="/simulator", tags=["simulator"], dependencies=[Depends(current_user), Depends(enabled)])
Phone = Annotated[str, Field(pattern=r"^\d{7,15}$")]


class Tap(BaseModel):
    id: str = Field(max_length=256)
    title: str = Field(max_length=200)
    kind: str = Field("button_reply", pattern="^(button_reply|list_reply)$")


class SimulatedMessage(BaseModel):
    phone: Phone = "919800000001"
    name: str = Field("Test Customer", max_length=100)
    text: str = Field("", max_length=4096)
    tap: Tap | None = None
    message_id: str | None = Field(None, max_length=200, description="Repeat an ID to test deduplication")


class PhoneIn(BaseModel):
    phone: Phone


async def deliver(session, phone: str, name: str, content: dict, message_id: str | None = None) -> dict:
    message_id = message_id or f"wamid.sim.{uuid4().hex}"
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "simulator", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "simulator", "phone_number_id": SIMULATED_PHONE_ID},
        "contacts": [{"wa_id": phone, "profile": {"name": name}}],
        "messages": [{"from": phone, "id": message_id, "timestamp": str(int(time.time())), **content}]}}]}]}
    body = json.dumps(payload).encode()
    result = await intake.receive(session, body, sign(body, SIMULATED_SECRET))
    return {"message_id": message_id, "duplicate": result["accepted"] == 0}


@router.post("/messages")
async def send(data: SimulatedMessage, session: Session):
    if data.tap:
        reply = {"id": data.tap.id, "title": data.tap.title}
        content = {"type": "interactive", "interactive": {"type": data.tap.kind, data.tap.kind: reply}}
    elif data.text.strip():
        content = {"type": "text", "text": {"body": data.text}}
    else:
        raise HTTPException(422, "Write a message")
    return await deliver(session, data.phone, data.name, content, data.message_id)


@router.post("/files")
async def send_file(session: Session, file: Annotated[UploadFile, File()], phone: Annotated[str, Form(pattern=r"^\d{7,15}$")] = "919800000001",
                    name: Annotated[str, Form(max_length=100)] = "Test Customer", caption: Annotated[str, Form(max_length=1024)] = "",
                    transcript: Annotated[str, Form(max_length=2000)] = ""):
    """Attach an image, document or voice message. For voice, `transcript` is what the customer 'said'."""
    data = await file.read(get_config().max_upload_mb * 1024 * 1024 + 1)
    if len(data) > get_config().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "File is too large")
    filename = file.filename or "file"
    mime = files.EXTENSIONS.get("." + filename.rsplit(".", 1)[-1].lower()) or files.base_mime(file.content_type or "application/octet-stream")
    kind = "image" if mime.startswith("image/") else "audio" if mime.startswith("audio/") else "document"
    if kind == "audio" and transcript:
        data = transcript.encode()  # the offline transcriber reads the stored text back
    media_id = uuid4().hex
    folder = files.resolve("simulator")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / media_id).write_bytes(data)
    (folder / f"{media_id}.mime").write_text(mime)
    media: dict = {"id": media_id, "mime_type": mime}
    if caption and kind != "audio":
        media["caption"] = caption
    if kind == "document":
        media["filename"] = filename
    return await deliver(session, phone, name, {"type": kind, kind: media})


@router.get("/chat/{phone}")
async def chat(phone: str, session: Session):
    conversation = await session.scalar(select(Conversation).join(Customer).where(Customer.phone == phone))
    if conversation is None:
        return {"conversation_id": None, "mode": "bot", "busy": False, "messages": []}
    found = list(await session.scalars(select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id.desc()).limit(100)))[::-1]
    return {"conversation_id": conversation.id, "mode": conversation.mode, "opt_in_status": conversation.customer.opt_in_status,
            "busy": conversation.mode == "bot" and any(m.direction == "in" and m.processed_at is None for m in found),
            "messages": [as_dict(m, "media_path", "media_id", has_media=bool(m.media_path)) for m in found
                         if m.direction == "in" or m.status in ("sent", "delivered", "read")]}


async def _conversation(session, phone: str) -> Conversation:
    conversation = await session.scalar(select(Conversation).join(Customer).where(Customer.phone == phone))
    if conversation is None:
        raise HTTPException(404, "Send a message first")
    return conversation


@router.post("/expire-window")
async def expire_window(data: PhoneIn, session: Session):
    """Pretend the customer last wrote 25 hours ago."""
    conversation = await _conversation(session, data.phone)
    conversation.last_inbound_at = datetime.now(UTC) - timedelta(hours=25)
    await session.commit()
    return {"window_open": False}


@router.post("/run-reminders")
async def run_reminders(data: PhoneIn, session: Session):
    """Make this customer's next reminders due now and send them."""
    conversation = await _conversation(session, data.phone)
    pending = select(Reminder.id).join(Appointment).where(Appointment.customer_id == conversation.customer_id, Reminder.status == "pending")
    ids = list(await session.scalars(pending))
    await session.execute(update(Reminder).where(Reminder.id.in_(ids)).values(due_at=datetime.now(UTC)))
    await session.commit()
    await reminders.send_due()
    results = await session.scalars(select(Reminder).where(Reminder.id.in_(ids)).execution_options(populate_existing=True))
    return [{"hours_before": r.hours_before, "status": r.status, "reason": r.reason} for r in results]


@router.post("/reset", status_code=204)
async def reset(data: PhoneIn, session: Session):
    """Delete this simulated customer and everything about them."""
    from app.api.customers import erase_customer
    customer_id = await session.scalar(select(Customer.id).where(Customer.phone == data.phone))
    if customer_id:
        await erase_customer(customer_id, session)
