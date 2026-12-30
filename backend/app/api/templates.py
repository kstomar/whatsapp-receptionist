from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Session, as_dict, find, owner_only
from app.models import MessageTemplate
from app.services.outbox import template_variables
from app.services.whatsapp import Client, SendError

router = APIRouter(prefix="/templates", tags=["templates"])
Owner = [Depends(owner_only)]


class TemplateIn(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_]{1,512}$")
    language: str = Field("en", pattern=r"^[a-z]{2,3}(_[A-Z]{2})?$")
    category: Literal["UTILITY", "MARKETING"] = "UTILITY"
    body: str = Field(min_length=1, max_length=1024)
    example: list[str] = Field(default_factory=list, max_length=20)


def template_dict(t: MessageTemplate) -> dict:
    return as_dict(t, variables=template_variables(t.body))


@router.get("")
async def templates(user: CurrentUser, session: Session):
    return [template_dict(t) for t in await session.scalars(select(MessageTemplate).order_by(MessageTemplate.name, MessageTemplate.language))]


def _check(data: TemplateIn) -> None:
    import re
    numbers = sorted({int(n) for n in re.findall(r"\{\{(\d+)\}\}", data.body)})
    if numbers != list(range(1, len(numbers) + 1)):
        raise HTTPException(422, "Number the variables {{1}}, {{2}}, ... without gaps")
    if len(data.example) != len(numbers) or not all(e.strip() for e in data.example):
        raise HTTPException(422, "Meta requires one example value for each variable")


@router.post("", dependencies=Owner, status_code=201)
async def create(data: TemplateIn, session: Session):
    _check(data)
    record = MessageTemplate(**data.model_dump())
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(409, "This name and language already exist") from None
    return template_dict(record)


@router.put("/{template_id}", dependencies=Owner)
async def update(template_id: int, data: TemplateIn, session: Session):
    record = await find(session, MessageTemplate, template_id)
    if record.status not in ("DRAFT", "REJECTED"):
        raise HTTPException(409, "Edit submitted templates in WhatsApp Manager, then sync")
    _check(data)
    for name, value in data.model_dump().items():
        setattr(record, name, value)
    record.status, record.error = "DRAFT", ""
    await session.commit()
    return template_dict(record)


@router.post("/{template_id}/submit", dependencies=Owner)
async def submit(template_id: int, session: Session):
    """Send to Meta for review. In simulator mode it is approved at once, so reminders can be tested."""
    record = await find(session, MessageTemplate, template_id)
    if record.status not in ("DRAFT", "REJECTED"):
        raise HTTPException(409, "This template is already submitted")
    client = await Client.load(session)
    if client.simulated:
        record.status, record.meta_id = "APPROVED", "simulated"
    else:
        try:
            result = await client.create_template(record.name, record.language, record.category, record.body, record.example)
        except SendError as error:
            record.error = str(error)
            await session.commit()
            raise HTTPException(502, f"Meta refused the template: {error}") from None
        record.status, record.meta_id, record.error = result.get("status", "PENDING"), result.get("id", ""), ""
    await session.commit()
    return template_dict(record)


@router.post("/sync", dependencies=Owner)
async def sync(user: CurrentUser, session: Session):
    """Copy names, wording and approval status from Meta, which is the source of truth."""
    client = await Client.load(session)
    if client.simulated:
        return await templates(user, session)
    try:
        remote = await client.list_templates()
    except SendError as error:
        raise HTTPException(502, str(error)) from None
    known = {(t.name, t.language): t for t in await session.scalars(select(MessageTemplate))}
    for item in remote:
        body = next((c.get("text", "") for c in item.get("components", []) if c["type"] == "BODY"), "")
        # Headers, buttons and named variables need extra parameters this application does not send.
        simple = all(c["type"] in ("BODY", "FOOTER") for c in item.get("components", []))
        record = known.get((item["name"], item["language"]))
        if record is None:
            if not simple:
                continue
            record = MessageTemplate(name=item["name"], language=item["language"], category=item["category"], body=body)
            session.add(record)
        record.body, record.category, record.status, record.meta_id = body or record.body, item["category"], item["status"], item["id"]
        reason = item.get("rejected_reason") or ""
        record.error = "" if reason == "NONE" else reason
    remote_keys = {(i["name"], i["language"]) for i in remote}
    for key, record in known.items():
        if key not in remote_keys and record.status != "DRAFT":
            record.status, record.error = "DRAFT", "No longer exists in WhatsApp Manager"
    await session.commit()
    return await templates(user, session)


@router.delete("/{template_id}", dependencies=Owner, status_code=204)
async def remove(template_id: int, session: Session):
    await session.delete(await find(session, MessageTemplate, template_id))
    await session.commit()
