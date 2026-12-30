import json
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select, update

from app import worker
from app.agents.context import Reply
from app.db import SessionLocal
from app.models import Appointment, Conversation, Customer, KnowledgeSource, Lead, Message, Reminder, UsageRecord
from app.queue import LockBusy, lock
from app.security import sign
from app.services import crm, google_calendar, intake, llm, media, outbox, web, whatsapp
from app.services.whatsapp import Status
from tests.conftest import drain
from tests.test_api import LIVE


def transport(monkeypatch, module, handler):
    """Answer the module's outgoing HTTP requests from a function, and record them."""
    calls = []

    async def handle(request):
        calls.append(request)
        result = handler(request)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(module, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    return calls


async def all_of(model, *order):
    async with SessionLocal() as session:
        return list(await session.scalars(select(model).order_by(*(order or [model.id]))))


async def conversation(last_inbound=timedelta(0), **customer) -> int:
    async with SessionLocal() as session:
        record = Conversation(customer=Customer(**{"phone": "919811111111", "name": "Asha", **customer}), state={}, last_inbound_at=datetime.now(UTC) - last_inbound)
        session.add(record)
        await session.commit()
        return record.id


async def queue(conversation_id, *replies):
    async with SessionLocal() as session:
        record = await session.get(Conversation, conversation_id)
        for reply in replies:
            outbox.queue_reply(session, record, reply)
            await session.flush()
        await session.commit()


async def due_now():
    async with SessionLocal() as session:
        await session.execute(update(Message).values(next_attempt_at=datetime.now(UTC)))
        await session.commit()


def accepted(request):
    return httpx.Response(200, json={"messages": [{"id": f"wamid.{datetime.now(UTC).timestamp()}"}]})


async def test_live_message_format(owner, monkeypatch):
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    calls = transport(monkeypatch, whatsapp, accepted)
    options = [{"id": f"o{i}", "title": "A very long option title that must be cut", "description": "d" * 100} for i in range(12)]
    await queue(await conversation(), Reply("Hello"), Reply("Pick", "buttons", options), Reply("Pick", "list", options),
                Reply("Here", "location", location={"latitude": 1.0, "longitude": 2.0, "name": "n", "address": "a"}))
    await outbox.send_pending(1)
    assert str(calls[0].url) == "https://graph.facebook.com/v26.0/555/messages" and calls[0].headers["authorization"] == "Bearer EAAG-secret-token"
    text, buttons, rows, location = (json.loads(c.content) for c in calls)
    assert text["to"] == "919811111111" and text["text"]["body"] == "Hello"
    assert len(buttons["interactive"]["action"]["buttons"]) == 3 and all(len(b["reply"]["title"]) <= 20 for b in buttons["interactive"]["action"]["buttons"])
    found = rows["interactive"]["action"]["sections"][0]["rows"]
    assert len(found) == 10 and all(len(r["title"]) <= 24 and len(r["description"]) <= 72 for r in found)
    assert location["location"]["latitude"] == 1.0
    assert {m.status for m in await all_of(Message)} == {"sent"}


async def test_customer_without_a_number_is_addressed_by_user_id(owner, monkeypatch):
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    calls = transport(monkeypatch, whatsapp, accepted)
    await queue(await conversation(phone=None, wa_user_id="IN.99"), Reply("Hello"))
    await outbox.send_pending(1)
    body = json.loads(calls[0].content)
    assert body["recipient"] == "IN.99" and "to" not in body


async def test_temporary_failures_are_retried_in_order(owner, monkeypatch):
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    answers = [httpx.ConnectError("down"), httpx.Response(429, json={"error": {"code": 130429, "message": "slow down"}})]
    calls = transport(monkeypatch, whatsapp, lambda request: answers.pop(0) if answers else accepted(request))
    await queue(await conversation(), Reply("first"), Reply("second"))
    for _ in range(3):
        await outbox.send_pending(1)
        await due_now()
    assert [json.loads(c.content)["text"]["body"] for c in calls] == ["first", "first", "first", "second"]
    assert [m.attempts for m in await all_of(Message)] == [3, 1]


async def test_permanent_failure_does_not_block_the_queue(owner, monkeypatch):
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    answers = [httpx.Response(400, json={"error": {"code": 131026, "message": "Undeliverable"}})]
    transport(monkeypatch, whatsapp, lambda request: answers.pop(0) if answers else accepted(request))
    await queue(await conversation(), Reply("first"), Reply("second"))
    await outbox.send_pending(1)
    first, second = await all_of(Message)
    assert first.status == "failed" and "Undeliverable" in first.error and second.status == "sent"


async def test_24_hour_window(owner):
    await queue(await conversation(timedelta(hours=25)), Reply("too late"))
    await outbox.send_pending(1)
    assert "24-hour" in (await all_of(Message))[0].error
    async with SessionLocal() as session:
        (await session.get(Conversation, 1)).mode = "human"
        await session.commit()
    assert (await owner.post("/api/conversations/1/messages", json={"text": "hi"})).status_code == 409


async def make_template(owner, name="appointment_reminder", language="en"):
    body = {"name": name, "language": language, "body": "Hi {{1}}, your {{2}} appointment is on {{3}}.", "example": ["Asha", "Haircut", "Mon 5 PM"]}
    template = (await owner.post("/api/templates", json=body)).json()
    return (await owner.post(f"/api/templates/{template['id']}/submit")).json()


async def test_templates_need_approval_opt_in_and_values(owner):
    await conversation(timedelta(hours=25))
    bad = await owner.post("/api/templates", json={"name": "x", "body": "Hi {{2}}", "example": ["a"]})
    assert bad.status_code == 422
    draft = (await owner.post("/api/templates", json={"name": "promo", "body": "Hello", "category": "MARKETING"})).json()
    approved = await make_template(owner)
    assert approved["status"] == "APPROVED" and approved["variables"] == 3

    async def send(template_id, values):
        return (await owner.post("/api/conversations/1/template", json={"template_id": template_id, "values": values})).status_code
    assert await send(approved["id"], ["a", "b", "c"]) == 409  # no opt-in yet
    await owner.post("/api/customers/1/consent", json={"opted_in": True, "source": "Signed form"})
    assert await send(draft["id"], []) == 409 and await send(approved["id"], ["a"]) == 409
    assert await send(approved["id"], ["Asha", "Haircut", "Mon"]) == 201
    await drain()
    message = (await all_of(Message))[0]
    assert message.status == "sent" and message.body == "Hi Asha, your Haircut appointment is on Mon."


async def booked(chat, opt_in: bool):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    await chat.say("yes")
    await chat.say("yes" if opt_in else "no")


async def reminders(owner, chat):
    return (await owner.post("/api/simulator/run-reminders", json={"phone": chat.phone})).json()


async def test_reminder_inside_the_window(owner, chat):
    await booked(chat, True)
    assert "sent" in [r["status"] for r in await reminders(owner, chat)]
    await drain()
    assert "Reminder: your Haircut appointment" in (await all_of(Message))[-1].body
    assert await reminders(owner, chat) == []  # never twice


async def test_reminder_needs_opt_in(owner, chat):
    await booked(chat, False)
    assert {r["reason"] for r in await reminders(owner, chat)} == {"Customer has not opted in"}


async def test_reminder_outside_the_window_uses_the_template(owner, chat):
    await booked(chat, True)
    await owner.post("/api/simulator/expire-window", json={"phone": chat.phone})
    assert "No approved template" in (await reminders(owner, chat))[0]["reason"]
    async with SessionLocal() as session:
        await session.execute(update(Reminder).values(status="pending"))
        await session.commit()
    await make_template(owner)
    assert (await reminders(owner, chat))[0]["status"] == "sent"
    await drain()
    message = (await all_of(Message))[-1]
    assert message.type == "template" and message.status == "sent" and "Rahul" in message.body


async def test_cancelled_appointments_send_no_reminder(owner, chat):
    await booked(chat, True)
    await owner.patch("/api/appointments/1", json={"status": "cancelled"})
    assert await reminders(owner, chat) == []
    assert {r.status for r in await all_of(Reminder)} == {"cancelled"}


async def test_status_updates_never_go_backwards(owner):
    await queue(await conversation(), Reply("hi"))
    await outbox.send_pending(1)
    message = (await all_of(Message))[0]
    for status, expected in [("read", "read"), ("delivered", "read"), ("sent", "read"), ("failed", "failed")]:
        async with SessionLocal() as session:
            await intake.apply_status(session, Status(message.wa_message_id, status, "131047: too old"))
            await session.commit()
        assert (await all_of(Message))[0].status == expected


async def test_lock_is_exclusive_and_released():
    async with lock("x"):
        with pytest.raises(LockBusy):
            async with lock("x"):
                pass
    async with lock("x"):
        pass


async def test_sweeper_recovers_lost_jobs(owner):
    await owner.post("/api/simulator/messages", json={"text": "hi"})
    from app.queue import get_redis
    await (await get_redis()).flushdb()  # the job is gone, the message is not
    async with SessionLocal() as session:
        await session.execute(update(Message).values(created_at=datetime.now(UTC) - timedelta(minutes=2)))
        await session.commit()
    await worker.sweep({})
    await drain()
    assert [m.direction for m in await all_of(Message)] == ["in", "out"]


SCHEMA = llm.object_schema(reply={"type": "string"}, note=llm.nullable())


async def test_anthropic_requests(owner, monkeypatch):
    saved = await owner.put("/api/integrations/llm", json={"config": {"provider": "anthropic"}, "secrets": {"api_key": "sk-test"}})
    assert saved.status_code == 200
    answers = [httpx.Response(529, json={})]
    good = httpx.Response(200, json={"stop_reason": "end_turn", "usage": {"input_tokens": 1000, "output_tokens": 100},
                                     "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": '{"reply": "Namaste", "note": null}'}]})
    calls = transport(monkeypatch, llm, lambda request: answers.pop(0) if answers else good)
    result = await llm.run(llm.Task("reply", "system", "prompt", SCHEMA, images=[("image/png", b"x")]))
    assert result == {"reply": "Namaste", "note": None} and len(calls) == 2
    body = json.loads(calls[-1].content)
    assert calls[-1].headers["anthropic-version"] == "2026-10-21" and calls[-1].headers["x-api-key"] == "sk-test"
    assert body["model"] == "claude-sonnet-5-6" and body["output_config"]["format"]["schema"] == SCHEMA and "temperature" not in body
    assert body["messages"][0]["content"][0]["type"] == "image"
    assert float((await all_of(UsageRecord))[0].cost_usd) == pytest.approx(0.003)


@pytest.mark.parametrize("answer", [
    httpx.Response(200, json={"stop_reason": "refusal", "content": []}), httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": "not json"}]}),
    httpx.Response(200, json={"stop_reason": "end_turn", "content": [{"type": "text", "text": "{}"}]}), httpx.Response(401, json={"error": "bad key"})])
async def test_bad_model_answers_are_errors(owner, monkeypatch, answer):
    await owner.put("/api/integrations/llm", json={"config": {"provider": "anthropic"}, "secrets": {"api_key": "sk-test"}})
    calls = transport(monkeypatch, llm, lambda request: answer)
    with pytest.raises(llm.LLMError):
        await llm.run(llm.Task("reply", "s", "p", SCHEMA))
    assert len(calls) == 1 and (await all_of(UsageRecord))[0].success is False


async def test_openai_compatible_requests(owner, monkeypatch):
    await owner.put("/api/integrations/llm", json={"config": {"provider": "openai_compatible", "base_url": "http://ollama:11434/v1", "reply_model": "qwen"}})
    calls = transport(monkeypatch, llm, lambda request: httpx.Response(200, json={"choices": [{"message": {"content": 'Sure: {"reply": "ok"}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}))
    assert (await llm.run(llm.Task("reply", "s", "p", SCHEMA)))["reply"] == "ok"
    body = json.loads(calls[0].content)
    assert str(calls[0].url) == "http://ollama:11434/v1/chat/completions" and body["model"] == "qwen" and body["max_tokens"]


async def test_transcription(owner, monkeypatch):
    await owner.put("/api/integrations/transcription", json={"config": {"provider": "openai_compatible", "model": "whisper", "price_per_minute": 0.6}, "secrets": {"api_key": "k"}})
    calls = transport(monkeypatch, media, lambda request: httpx.Response(200, json={"text": "haircut price?", "duration": 30}))
    async with SessionLocal() as session:
        assert await media.transcribe(session, b"OggSdata", Message(media_mime="audio/ogg", conversation_id=None)) == "haircut price?"
    assert b"whisper" in calls[0].content and float((await all_of(UsageRecord))[0].cost_usd) == pytest.approx(0.3)


async def test_google_calendar(owner, chat, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    account = json.dumps({"client_email": "bot@project.iam.gserviceaccount.com", "private_key": pem, "private_key_id": "1"})
    await owner.put("/api/integrations/google_calendar", json={"config": {"enabled": True, "calendar_id": "shop@example.com"}, "secrets": {"service_account_json": account}})
    from tests.test_availability import DAY, at
    events = [{"start": {"dateTime": at(10).isoformat()}, "end": {"dateTime": at(17).isoformat()}},
              {"start": {"dateTime": at(17).isoformat()}, "end": {"dateTime": at(18).isoformat()}, "transparency": "transparent"},
              {"start": {"dateTime": at(17).isoformat()}, "end": {"dateTime": at(18).isoformat()}, "extendedProperties": {"private": {"receptionist_uid": "x"}}}]
    stored = {}

    def google(request):
        if request.url.path == "/token":
            claims = jwt.decode(dict(httpx.QueryParams(request.content.decode()))["assertion"], key.public_key(), algorithms=["RS256"], audience="https://oauth2.googleapis.com/token")
            assert claims["iss"].startswith("bot@")
            return httpx.Response(200, json={"access_token": "token"})
        if request.method == "GET":
            return httpx.Response(200, json={"items": events})
        event_id = request.url.path.rsplit("/", 1)[-1]
        if request.method == "PUT":
            if event_id not in stored:
                return httpx.Response(404)
            stored[event_id] = json.loads(request.content)
        elif request.method == "POST":
            body = json.loads(request.content)
            stored[body["id"]] = body
        else:
            stored.pop(event_id, None)
            return httpx.Response(204)
        return httpx.Response(200, json={})
    transport(monkeypatch, google_calendar, google)
    slots = (await owner.get("/api/appointments/slots", params={"service_id": 1, "day": DAY.isoformat()})).json()
    assert len(slots) == 2  # only 17:00 and 17:30; free and own events do not block
    await owner.post("/api/appointments", json={"service_id": 1, "staff_id": 1, "starts_at": slots[0]["starts_at"], "phone": "919833333333", "name": "Asha"})
    await worker.sync_external({})
    assert [e["summary"] for e in stored.values()] == ["Haircut – Asha"]
    await owner.post("/api/appointments/1/move", json={"staff_id": 1, "starts_at": slots[1]["starts_at"]})
    await worker.sync_external({})
    assert len(stored) == 1 and next(iter(stored.values()))["start"]["dateTime"] == at(17, 30).isoformat()
    await owner.patch("/api/appointments/1", json={"status": "cancelled"})
    await worker.sync_external({})
    assert stored == {} and not (await all_of(Appointment))[0].calendar_pending
    transport(monkeypatch, google_calendar, lambda request: httpx.Response(500))
    assert (await owner.get("/api/appointments/slots", params={"service_id": 1, "day": DAY.isoformat()})).status_code == 502


async def test_crm_webhook_is_signed_and_retried(owner, chat, monkeypatch):
    await owner.put("/api/integrations/crm", json={"config": {"enabled": True, "webhook_url": "https://93.184.215.14/hook"}, "secrets": {"signing_secret": "s3"}})
    await chat.say("how much is a haircut?")
    answers = [httpx.Response(500)]
    calls = transport(monkeypatch, web, lambda request: answers.pop(0) if answers else httpx.Response(200))
    await worker.sync_external({})
    assert (await all_of(Lead))[0].crm_attempts == 1
    await worker.sync_external({})
    lead = (await all_of(Lead))[0]
    assert not lead.crm_pending and lead.crm_error == ""
    assert calls[-1].headers["x-signature-256"] == sign(calls[-1].content, "s3")
    assert json.loads(calls[-1].content)["lead"]["service"] == "Haircut"
    await owner.put("/api/integrations/crm", json={"config": {"webhook_url": "http://127.0.0.1/x"}})
    async with SessionLocal() as session:
        with pytest.raises(crm.CrmError):
            await crm.post({"webhook_url": "http://127.0.0.1/x", "signing_secret": ""}, {})
        await session.rollback()


async def test_website_source_follows_redirects_safely(owner, monkeypatch):
    pages = {"/": httpx.Response(302, headers={"location": "/about"}), "/about": httpx.Response(200, html="<title>About us</title><nav>Menu</nav><p>We opened in 1998 near the lake.</p>"),
             "/evil": httpx.Response(302, headers={"location": "http://169.254.169.254/"})}
    transport(monkeypatch, web, lambda request: pages[request.url.path])
    await owner.post("/api/knowledge/urls", json={"url": "https://93.184.215.14/"})
    await owner.post("/api/knowledge/urls", json={"url": "https://93.184.215.14/evil"})
    await drain()
    good, evil = await all_of(KnowledgeSource)
    assert good.status == "ready" and good.title == "About us" and "1998" in good.content and "Menu" not in good.content
    assert evil.status == "failed" and "private network" in evil.error
