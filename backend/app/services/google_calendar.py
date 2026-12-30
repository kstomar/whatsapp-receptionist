"""Google Calendar through a service account that the owner shares a calendar with."""
import json
import time as clock
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment, BusinessSettings, Staff
from app.queue import get_redis
from app.services.settings import get_integration

API = "https://www.googleapis.com/calendar/v3"
MARKER = "receptionist_uid"


class CalendarError(Exception):
    """Google could not be reached or refused. Availability is then unknown, never assumed free."""


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=15)


async def _token(client: httpx.AsyncClient, account: dict) -> str:
    redis = await get_redis()
    key = f"google-token:{account['client_email']}:{account.get('private_key_id', '')}"
    if cached := await redis.get(key):
        return cached.decode()
    now = int(clock.time())
    assertion = jwt.encode(
        {"iss": account["client_email"], "scope": "https://www.googleapis.com/auth/calendar",
         "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600},
        account["private_key"], algorithm="RS256")
    response = await client.post("https://oauth2.googleapis.com/token", data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
    response.raise_for_status()
    token = response.json()["access_token"]
    await redis.set(key, token, ex=3000)
    return token


async def _request(config: dict, method: str, path: str, **kwargs) -> httpx.Response:
    try:
        account = json.loads(config["service_account_json"])
        async with http_client() as client:
            token = await _token(client, account)
            return await client.request(method, API + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    except (httpx.HTTPError, ValueError, KeyError, jwt.PyJWTError) as error:
        raise CalendarError(f"Google Calendar: {type(error).__name__}: {error}") from error


def _check(response: httpx.Response) -> None:
    if response.is_error:
        raise CalendarError(f"Google Calendar returned {response.status_code}: {response.text[:200]}")


def calendar_for(config: dict, staff: Staff) -> str:
    return staff.google_calendar_id or config["calendar_id"]


async def busy_times(session: AsyncSession, business: BusinessSettings, staff: Staff,
                     start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """External events only. Our own appointments are excluded; the database already covers them."""
    config = await get_integration(session, "google_calendar")
    if not config["enabled"]:
        return []
    calendar = calendar_for(config, staff)
    if not calendar:
        raise CalendarError("Google Calendar is enabled but no calendar ID is set.")
    zone, busy, page = ZoneInfo(business.timezone), [], None
    while True:
        params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true", "maxResults": 2500}
        if page:
            params["pageToken"] = page
        response = await _request(config, "GET", f"/calendars/{calendar.replace('#', '%23')}/events",
                                  params=params)
        _check(response)
        data = response.json()
        for event in data.get("items", []):
            private = event.get("extendedProperties", {}).get("private", {})
            if event.get("status") == "cancelled" or event.get("transparency") == "transparent" or MARKER in private:
                continue
            busy.append((_moment(event["start"], zone), _moment(event["end"], zone)))
        page = data.get("nextPageToken")
        if not page:
            return busy


def _moment(value: dict, zone: ZoneInfo) -> datetime:
    if "dateTime" in value:
        return datetime.fromisoformat(value["dateTime"])
    return datetime.fromisoformat(value["date"]).replace(tzinfo=zone)


async def sync_appointment(session: AsyncSession, appointment: Appointment) -> None:
    """Idempotent: the event ID is derived from the appointment, so retries never duplicate."""
    config = await get_integration(session, "google_calendar")
    calendar = calendar_for(config, appointment.staff) if config["enabled"] else ""
    if not calendar:
        appointment.calendar_pending = False
        return
    base = f"/calendars/{calendar.replace('#', '%23')}/events"
    event_id = appointment.uid
    if appointment.status == "cancelled":
        response = await _request(config, "DELETE", f"{base}/{event_id}")
        if response.status_code not in (404, 410):
            _check(response)
    else:
        body = {
            "summary": f"{appointment.service.name} – {appointment.customer.label}",
            "description": f"WhatsApp: {appointment.customer.phone or appointment.customer.label}\n{appointment.notes}".strip(),
            "start": {"dateTime": appointment.starts_at.isoformat()},
            "end": {"dateTime": appointment.ends_at.isoformat()},
            "status": "confirmed",
            "extendedProperties": {"private": {MARKER: appointment.uid}},
        }
        response = await _request(config, "PUT", f"{base}/{event_id}", json=body)
        if response.status_code == 404:
            response = await _request(config, "POST", base, json={**body, "id": event_id})
        _check(response)
        appointment.calendar_event_id = event_id
    appointment.calendar_pending = False
    appointment.calendar_error = ""


async def test_connection(session: AsyncSession, business: BusinessSettings) -> str:
    config = await get_integration(session, "google_calendar")
    if not config["calendar_id"]:
        raise CalendarError("Set a calendar ID first.")
    now = datetime.now(ZoneInfo(business.timezone))
    response = await _request(config, "GET", f"/calendars/{config['calendar_id'].replace('#', '%23')}/events",
                              params={"timeMin": now.isoformat(), "timeMax": (now + timedelta(days=1)).isoformat()})
    _check(response)
    return "Connected"
