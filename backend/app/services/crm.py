"""Optional CRM integration: a signed JSON webhook that Zapier, Make, n8n or any CRM endpoint can receive."""
import json
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Lead
from app.security import sign
from app.services import web
from app.services.settings import get_integration


class CrmError(Exception):
    pass


async def post(config: dict, payload: dict) -> None:
    body = json.dumps(payload, default=str).encode()
    headers = {"Content-Type": "application/json"}
    if config["signing_secret"]:
        headers["X-Signature-256"] = sign(body, config["signing_secret"])
    try:
        response, _ = await web.request("POST", config["webhook_url"], content=body, headers=headers)
    except (httpx.HTTPError, web.UnsafeUrl) as error:
        raise CrmError(f"{type(error).__name__}: {error}") from error
    if not response.is_success:
        raise CrmError(f"CRM returned HTTP {response.status_code}")


async def sync_lead(session: AsyncSession, lead: Lead) -> None:
    config = await get_integration(session, "crm")
    if config["enabled"] and config["webhook_url"]:
        customer = lead.customer
        await post(config, {"event": "lead.updated", "sent_at": datetime.now(UTC), "lead": {
            "id": lead.id, "status": lead.status, "service": lead.service.name if lead.service else None,
            "requirement": lead.requirement, "preferred_time": lead.preferred_time, "budget": lead.budget,
            "customer": {"name": customer.name, "phone": customer.phone, "email": customer.email, "language": customer.language}}})
    lead.crm_pending, lead.crm_error = False, ""
