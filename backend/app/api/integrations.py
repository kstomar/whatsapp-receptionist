import secrets as random
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import Session, owner_only
from app.services import crm, google_calendar, llm
from app.services.google_calendar import CalendarError
from app.services.llm import LLMError, object_schema
from app.services.settings import INTEGRATIONS, get_business, get_integration, save_integration
from app.services.whatsapp import Client, SendError

router = APIRouter(prefix="/integrations", tags=["integrations"], dependencies=[Depends(owner_only)])
CHOICES = {
    ("whatsapp", "mode"): {"simulator", "live"},
    ("llm", "provider"): {"mock", "anthropic", "openai", "openai_compatible"},
    ("transcription", "provider"): {"mock", "disabled", "openai_compatible"},
}


class IntegrationIn(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str | None] = Field(default_factory=dict)


def public(key: str, stored: dict) -> dict:
    """Secrets are write-only: the API only says whether each one is set."""
    spec = INTEGRATIONS[key]
    return {"key": key, "config": {name: stored[name] for name in spec["config"]},
            "secrets": {name: bool(stored[name]) for name in spec["secrets"]}}


def known(key: str) -> None:
    if key not in INTEGRATIONS:
        raise HTTPException(404, "Not found")


@router.get("")
async def integrations(session: Session):
    return [public(key, await get_integration(session, key)) for key in INTEGRATIONS]


@router.put("/{key}")
async def update(key: str, data: IntegrationIn, session: Session):
    known(key)
    defaults = INTEGRATIONS[key]["config"]
    for name, value in data.config.items():
        if name not in defaults:
            raise HTTPException(422, f"Unknown setting: {name}")
        expected = (int, float) if isinstance(defaults[name], float) else type(defaults[name])
        if not isinstance(value, expected) or (isinstance(value, bool) and expected is not bool):
            raise HTTPException(422, f"Wrong type for {name}")
        if value not in CHOICES.get((key, name), {value}):
            raise HTTPException(422, f"Unknown value for {name}")
        if isinstance(value, (int, float)) and value < 0:
            raise HTTPException(422, f"{name} cannot be negative")
        if isinstance(value, str):
            data.config[name] = value.strip()
    merged = {**await get_integration(session, key), **data.config, **{k: v for k, v in data.secrets.items() if v}}
    merged |= {k: "" for k, v in data.secrets.items() if v is None}
    if key == "whatsapp" and merged["mode"] == "live":
        missing = [n for n in ("phone_number_id", "business_account_id", "access_token", "app_secret", "verify_token") if not merged[n]]
        if missing:
            raise HTTPException(422, f"Live mode also needs: {', '.join(missing).replace('_', ' ')}")
    if key == "llm" and merged["provider"] in ("anthropic", "openai") and not merged["api_key"]:
        raise HTTPException(422, "This provider needs an API key")
    if key == "llm" and merged["provider"] == "openai_compatible" and not merged["base_url"]:
        raise HTTPException(422, "Enter the base URL of the server")
    await save_integration(session, key, data.config, data.secrets)
    await session.commit()
    return public(key, await get_integration(session, key))


@router.post("/whatsapp/verify-token")
async def new_verify_token(session: Session):
    """Create a verify token and show it once, to paste into the Meta dashboard."""
    token = random.token_urlsafe(24)
    await save_integration(session, "whatsapp", {}, {"verify_token": token})
    await session.commit()
    return {"verify_token": token}


@router.post("/{key}/test")
async def test(key: str, session: Session):
    known(key)
    try:
        if key == "whatsapp":
            message = await (await Client.load(session)).check()
        elif key == "llm":
            messages = []
            for purpose in ("understand", "reply"):  # the two purposes may use different models
                config = await get_integration(session, "llm")
                if config["provider"] == "mock":
                    return {"ok": True, "message": "Offline mode: no connection needed"}
                result = await llm.run(llm.Task(purpose, "Answer briefly.", "Say hello in Hinglish.", object_schema(reply={"type": "string"})))
                messages.append(result["reply"][:100])
            message = f"Working. Replies: {' / '.join(messages)}"
        elif key == "google_calendar":
            message = await google_calendar.test_connection(session, await get_business(session))
        elif key == "crm":
            await crm.post(await get_integration(session, "crm"), {"event": "test"})
            message = "Test event delivered"
        else:
            config = await get_integration(session, "transcription")
            message = "Send a voice message to test" if config["provider"] == "openai_compatible" else "No connection needed"
    except (SendError, LLMError, CalendarError, crm.CrmError, httpx.HTTPError) as error:
        return {"ok": False, "message": str(error)}
    return {"ok": True, "message": message}
