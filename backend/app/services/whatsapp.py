"""Meta WhatsApp Cloud API: webhook parsing, message formatting and delivery."""
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Customer, Message
from app.services import files
from app.services.settings import get_integration

RETRYABLE_CODES = {1, 2, 4, 80007, 130429, 131000, 131016, 131048, 131056, 133004}  # temporary faults and rate limits


class SendError(Exception):
    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Inbound:
    wa_message_id: str
    phone: str | None
    user_id: str | None
    profile_name: str
    type: str
    sent_at: datetime
    body: str = ""
    choice: str = ""
    media_id: str | None = None
    media_mime: str = ""
    media_name: str = ""
    new_phone: str | None = None


@dataclass
class Status:
    wa_message_id: str
    status: str
    error: str = ""


def parse_webhook(payload: dict, phone_number_id: str) -> tuple[list[Inbound], list[Status]]:
    messages, statuses = [], []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if change.get("field") != "messages" or value.get("metadata", {}).get("phone_number_id") != phone_number_id:
                continue
            contacts = value.get("contacts", [])
            for raw in value.get("messages", []):
                if parsed := _parse_message(raw, contacts):
                    messages.append(parsed)
            for raw in value.get("statuses", []):
                errors = "; ".join(f"{e.get('code')}: {e.get('error_data', {}).get('details') or e.get('title', '')}" for e in raw.get("errors", []))
                statuses.append(Status(raw["id"], raw["status"], errors))
    return messages, statuses


def _parse_message(raw: dict, contacts: list[dict]) -> Inbound | None:
    phone, user_id = raw.get("from") or None, raw.get("from_user_id") or None
    contact = next((c for c in contacts if (phone and c.get("wa_id") == phone) or (user_id and c.get("user_id") == user_id)),
                   contacts[0] if len(contacts) == 1 else {})
    user_id = user_id or contact.get("user_id")
    if not raw.get("id") or not (phone or user_id):
        return None
    kind = raw.get("type", "unsupported")
    message = Inbound(raw["id"], phone, user_id, contact.get("profile", {}).get("name", "")[:200], kind,
                      datetime.fromtimestamp(int(raw.get("timestamp", datetime.now(UTC).timestamp())), UTC))
    content = raw.get(kind, {}) if isinstance(raw.get(kind), dict) else {}
    if kind == "text":
        message.body = content.get("body", "")
    elif kind == "interactive":
        reply = content.get("button_reply") or content.get("list_reply") or {}
        message.body, message.choice = reply.get("title", ""), reply.get("id", "")
    elif kind == "button":
        message.body = content.get("text", "")
    elif kind in ("image", "document", "audio", "video"):
        message.media_id, message.media_mime = content.get("id"), content.get("mime_type", "")
        message.body, message.media_name = content.get("caption", ""), content.get("filename", "")[:200]
    elif kind == "system" and content.get("wa_id"):
        message.new_phone = content["wa_id"]
    message.body = message.body[:4096]
    return message


def _address(customer: Customer) -> dict:
    return {"to": customer.phone} if customer.phone else {"recipient": customer.wa_user_id}


def build_payload(message: Message, customer: Customer) -> dict:
    """Format a stored message for Meta, within its limits on lengths and counts."""
    base = {"messaging_product": "whatsapp", "recipient_type": "individual", **_address(customer), "type": message.type}
    body, options = message.body, message.payload.get("options", [])
    if message.type == "template":
        template = message.payload["template"]
        components = [{"type": "body", "parameters": [{"type": "text", "text": v} for v in template["values"]]}] if template["values"] else []
        return base | {"template": {"name": template["name"], "language": {"code": template["language"]}, "components": components}}
    if message.type == "buttons":
        return base | {"type": "interactive", "interactive": {"type": "button", "body": {"text": body[:1024]}, "action": {"buttons": [
            {"type": "reply", "reply": {"id": o["id"][:256], "title": o["title"][:20]}} for o in options[:3]]}}}
    if message.type == "list":
        rows = [{"id": o["id"][:200], "title": o["title"][:24], **({"description": o["description"][:72]} if o.get("description") else {})}
                for o in options[:10]]
        return base | {"type": "interactive", "interactive": {"type": "list", "body": {"text": body[:4096]}, "action": {
            "button": message.payload.get("button", "Choose")[:20], "sections": [{"rows": rows}]}}}
    if message.type == "location":
        return base | {"location": message.payload["location"]}
    return base | {"type": "text", "text": {"body": body[:4096], "preview_url": False}}


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=20)


class Client:
    """Live Graph API client. In simulator mode nothing leaves the server."""

    def __init__(self, config: dict):
        self.config = config
        self.simulated = config["mode"] == "simulator"
        self.base = f"https://graph.facebook.com/{config['graph_version']}"
        self.headers = {"Authorization": f"Bearer {config['access_token']}"}

    @classmethod
    async def load(cls, session: AsyncSession) -> "Client":
        return cls(await get_integration(session, "whatsapp"))

    async def _call(self, method: str, path: str, **kwargs) -> dict:
        if not self.config["access_token"] or not self.config["phone_number_id"]:
            raise SendError("WhatsApp credentials are not configured", retryable=False)
        try:
            async with http_client() as client:
                response = await client.request(method, f"{self.base}/{path}", headers=self.headers, **kwargs)
        except httpx.HTTPError as error:
            raise SendError(f"Network error: {type(error).__name__}", retryable=True) from error
        if response.is_success:
            return response.json()
        try:
            detail = response.json().get("error", {})
        except ValueError:
            detail = {}
        code = detail.get("code", 0)
        explanation = detail.get("error_data", {}).get("details") or detail.get("error_user_msg") or detail.get("message") or f"HTTP {response.status_code}"
        raise SendError(f"{code}: {explanation}"[:500], retryable=response.status_code >= 500 or response.status_code == 429 or code in RETRYABLE_CODES)

    async def send(self, message: Message, customer: Customer) -> str:
        payload = build_payload(message, customer)
        if self.simulated:
            return f"sim-out-{uuid4().hex}"
        return (await self._call("POST", f"{self.config['phone_number_id']}/messages", json=payload))["messages"][0]["id"]

    async def mark_read(self, wa_message_id: str) -> None:
        if not self.simulated:
            await self._call("POST", f"{self.config['phone_number_id']}/messages", json={
                "messaging_product": "whatsapp", "status": "read", "message_id": wa_message_id})

    async def download(self, media_id: str) -> tuple[bytes, str]:
        if self.simulated:
            path = files.resolve(f"simulator/{media_id}")
            if not media_id.isalnum() or not path.is_file():
                raise SendError("Simulated file not found", retryable=False)
            return path.read_bytes(), path.with_name(media_id + ".mime").read_text()
        info = await self._call("GET", media_id)
        try:
            async with http_client() as client:
                response = await client.get(info["url"], headers=self.headers, follow_redirects=True)
                response.raise_for_status()
        except httpx.HTTPError as error:
            raise SendError(f"Media download failed: {type(error).__name__}", retryable=True) from error
        return response.content, info.get("mime_type", "")

    async def check(self) -> str:
        if self.simulated:
            return "Simulator mode: no connection needed"
        info = await self._call("GET", self.config["phone_number_id"], params={"fields": "display_phone_number,verified_name"})
        return f"Connected to {info.get('verified_name', '')} ({info.get('display_phone_number', '')})"

    async def list_templates(self) -> list[dict]:
        found, params = [], {"limit": 100, "fields": "id,name,language,category,status,components,rejected_reason"}
        while True:
            data = await self._call("GET", f"{self.config['business_account_id']}/message_templates", params=params)
            found += data.get("data", [])
            cursor = data.get("paging", {}).get("cursors", {}).get("after")
            if not cursor or not data.get("paging", {}).get("next"):
                return found
            params["after"] = cursor

    async def create_template(self, name: str, language: str, category: str, body: str, example: list[str]) -> dict:
        component = {"type": "BODY", "text": body, **({"example": {"body_text": [example]}} if example else {})}
        return await self._call("POST", f"{self.config['business_account_id']}/message_templates", json={
            "name": name, "language": language, "category": category, "components": [component]})
