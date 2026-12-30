import asyncio
import json

import pytest
from sqlalchemy import func, select, text

from app.db import SessionLocal
from app.models import Appointment, Customer, Integration, Message
from app.security import sign
from app.services import web
from tests.conftest import drain

LIVE = {"config": {"mode": "live", "phone_number_id": "555", "business_account_id": "777"},
        "secrets": {"access_token": "EAAG-secret-token", "app_secret": "real-app-secret", "verify_token": "verify-me"}}
PAGES = ["/overview", "/conversations", "/customers", "/leads", "/leads.csv", "/appointments", "/business", "/hours", "/holidays", "/services", "/staff", "/faqs",
         "/knowledge", "/templates", "/analytics", "/integrations", "/usage", "/auth/users", "/auth/me"]


async def test_everything_needs_a_login(anonymous):
    for path in PAGES + ["/simulator/chat/919800000001", "/conversations/1/messages", "/business/logo"]:
        assert (await anonymous.get(f"/api{path}")).status_code == 401, path


async def test_every_page_loads(owner, chat):
    await chat.say("I want a haircut tomorrow at 5 pm, book it")
    await chat.say("Rahul")
    await chat.say("yes")
    for path in PAGES:
        response = await owner.get(f"/api{path}")
        assert response.status_code == 200, (path, response.text)
    analytics = (await owner.get("/api/analytics?days=7")).json()
    assert analytics["daily"][-1]["received"] == 3 and analytics["appointments"] == 1 and len(analytics["daily"]) == 7
    assert (await owner.get("/api/usage")).json()["total"]["requests"] >= 1
    assert (await owner.get("/api/overview")).json()["upcoming"][0]["service"] == "Haircut"


async def test_login_rules(anonymous):
    assert (await anonymous.post("/api/auth/login", json={"email": "owner@example.com", "password": "wrong"})).status_code == 401
    for _ in range(9):
        await anonymous.post("/api/auth/login", json={"email": "owner@example.com", "password": "wrong"})
    assert (await anonymous.post("/api/auth/login", json={"email": "owner@example.com", "password": "owner-password"})).status_code == 429


async def test_cross_site_requests_are_refused(owner):
    assert (await owner.patch("/api/business", json={"name": "Evil"}, headers={"X-Requested-With": ""})).status_code == 403


async def test_staff_permissions_and_password_change(owner):
    created = await owner.post("/api/auth/users", json={"email": "neha@example.com", "name": "Neha", "password": "neha-password"})
    assert created.status_code == 201 and "password_hash" not in created.json()
    assert (await owner.patch("/api/auth/users/1", json={"is_active": False})).status_code == 400
    owner.cookies.clear()
    await owner.post("/api/auth/login", json={"email": "neha@example.com", "password": "neha-password"})
    assert (await owner.get("/api/conversations")).status_code == 200
    for method, path, body in [("PATCH", "/business", {"name": "X"}), ("GET", "/integrations", None), ("GET", "/usage", None), ("GET", "/auth/users", None),
                               ("POST", "/services", {"name": "X"}), ("PUT", "/hours", []), ("POST", "/knowledge/texts", {"title": "a", "content": "b"}), ("DELETE", "/customers/1", None)]:
        assert (await owner.request(method, f"/api{path}", json=body)).status_code == 403, path
    old = dict(owner.cookies)
    assert (await owner.post("/api/auth/password", json={"current": "neha-password", "new": "a-new-password"})).status_code == 200
    assert (await owner.get("/api/auth/me")).status_code == 200
    owner.cookies.clear()
    owner.cookies.update(old)
    assert (await owner.get("/api/auth/me")).status_code == 401


async def test_secrets_are_encrypted_and_never_returned(owner):
    response = await owner.put("/api/integrations/whatsapp", json=LIVE)
    assert response.status_code == 200 and response.json()["secrets"]["access_token"] is True
    assert "EAAG" not in response.text and "EAAG" not in (await owner.get("/api/integrations")).text
    async with SessionLocal() as session:
        assert "EAAG" not in (await session.get(Integration, "whatsapp")).secrets
    kept = await owner.put("/api/integrations/whatsapp", json={"config": {}, "secrets": {"access_token": ""}})
    assert kept.json()["secrets"]["access_token"] is True


async def test_integration_validation(owner):
    assert (await owner.put("/api/integrations/whatsapp", json={"config": {"mode": "live"}})).status_code == 422
    assert (await owner.put("/api/integrations/llm", json={"config": {"provider": "anthropic"}})).status_code == 422
    assert (await owner.put("/api/integrations/llm", json={"config": {"provider": "nonsense"}})).status_code == 422
    assert (await owner.put("/api/integrations/llm", json={"config": {"reply_input_price": -1}})).status_code == 422
    assert (await owner.put("/api/integrations/unknown", json={})).status_code == 404


def webhook(message_id="wamid.1", phone_number_id="555", **message) -> bytes:
    message = {"id": message_id, "timestamp": "1790000000", "type": "text", "text": {"body": "hi"}, **message}
    return json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "777", "changes": [{"field": "messages", "value": {
        "metadata": {"phone_number_id": phone_number_id}, "contacts": [{"wa_id": message.get("from"), "user_id": message.get("from_user_id"), "profile": {"name": "Asha"}}],
        "messages": [message]}}]}]}).encode()


async def post(client, body, secret="real-app-secret"):
    return await client.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign(body, secret)})


async def count(model):
    async with SessionLocal() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def test_webhook_signature_and_verification(owner):
    body = webhook(**{"from": "919811111111"})
    assert (await post(owner, body)).status_code == 503  # simulator mode takes no outside traffic
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    assert (await owner.post("/webhook/whatsapp", content=body)).status_code == 401
    assert (await post(owner, body, "wrong")).status_code == 401
    assert (await post(owner, body, "simulator-app-secret")).status_code == 401
    assert (await owner.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256=é".encode()})).status_code == 401
    assert await count(Message) == 0
    assert (await post(owner, body)).status_code == 200 and (await post(owner, body)).status_code == 200
    assert await count(Message) == 1
    assert (await post(owner, webhook("wamid.2", "someone-else", **{"from": "919811111111"}))).status_code == 200
    assert await count(Message) == 1
    query = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}
    assert (await owner.get("/webhook/whatsapp", params=query)).text == "42"
    assert (await owner.get("/webhook/whatsapp", params=query | {"hub.verify_token": "no"})).status_code == 403
    assert (await owner.post("/api/simulator/messages", json={"text": "hi"})).status_code == 409


async def test_customers_without_a_phone_number(owner):
    await owner.put("/api/integrations/whatsapp", json=LIVE)
    await post(owner, webhook("a", from_user_id="IN.1234567890"))
    assert await count(Customer) == 1
    await post(owner, webhook("b", from_user_id="IN.1234567890", **{"from": "919811111111"}))  # number appears later
    await post(owner, webhook("c", **{"from": "919811111111"}))
    async with SessionLocal() as session:
        customers = list(await session.scalars(select(Customer)))
        assert len(customers) == 1 and customers[0].phone == "919811111111" and customers[0].wa_user_id == "IN.1234567890"


@pytest.mark.parametrize("url", ["http://localhost/", "http://127.0.0.1:8000/", "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/", "http://[::1]/", "ftp://example.com/", "http://0.0.0.0/"])
async def test_private_addresses_are_refused(owner, url):
    with pytest.raises(web.UnsafeUrl):
        await web.resolve_public(url)
    assert (await owner.post("/api/knowledge/urls", json={"url": url})).status_code == 422


async def test_knowledge_files(owner):
    from io import BytesIO

    from docx import Document
    document = Document()
    document.add_paragraph("Our cancellation policy: please cancel at least four hours before your visit.")
    buffer = BytesIO()
    document.save(buffer)
    assert (await owner.post("/api/knowledge/files", files={"file": ("policy.docx", buffer.getvalue())})).status_code == 201
    assert (await owner.post("/api/knowledge/files", files={"file": ("../../evil.txt", b"Gift cards are sold at the front desk.")})).status_code == 201
    assert (await owner.post("/api/knowledge/files", files={"file": ("broken.pdf", b"not a pdf")})).status_code == 201
    assert (await owner.post("/api/knowledge/files", files={"file": ("run.exe", b"MZ")})).status_code == 422
    await drain()
    sources = {s["title"]: s for s in (await owner.get("/api/knowledge")).json()}
    assert sources["policy.docx"]["status"] == "ready" and sources["broken.pdf"]["status"] == "failed" and sources["broken.pdf"]["error"]
    found = (await search(owner, "cancellation policy")).json()
    assert found[0]["title"] == "policy.docx"
    assert (await owner.delete(f"/api/knowledge/{sources['policy.docx']['id']}")).status_code == 204
    assert not any(p["title"] == "policy.docx" for p in (await search(owner, "cancellation policy")).json())


async def search(client, query):
    """The search runs in the worker, so keep one going until the answer arrives."""
    request = asyncio.create_task(client.post("/api/knowledge/search", json={"query": query}))
    while not request.done():
        await drain()
        await asyncio.sleep(0.02)
    return await request


async def test_search_without_a_worker_says_so(owner, monkeypatch):
    async def nobody(*args):
        raise TimeoutError
    monkeypatch.setattr("app.api.knowledge.ask", nobody)
    assert (await owner.post("/api/knowledge/search", json={"query": "wifi"})).status_code == 503


async def test_faq_changes_reach_the_knowledge_base(owner):
    faq = (await owner.post("/api/faqs", json={"question": "Do you have wifi?", "answer": "Yes, ask reception."})).json()
    await owner.put(f"/api/faqs/{faq['id']}", json={"question": "Do you have wifi?", "answer": "The network is GlowGuest."})
    await drain()
    found = (await search(owner, "wifi")).json()
    assert len(found) == 1 and "GlowGuest" in found[0]["content"]
    await owner.delete(f"/api/faqs/{faq['id']}")
    assert (await search(owner, "wifi")).json() == []


async def test_business_validation(owner):
    for body in ({"timezone": "Mars/Base"}, {"currency": "rupees"}, {"languages": []}, {"default_language": "fr"}, {"languages": ["hi"]}, {"name": None}):
        assert (await owner.patch("/api/business", json=body)).status_code == 422, body
    assert (await owner.patch("/api/business", json={"name": "New", "latitude": None})).json()["name"] == "New"
    overlap = [{"weekday": 0, "start_time": "09:00", "end_time": "13:00"}, {"weekday": 0, "start_time": "12:00", "end_time": "18:00"}]
    assert (await owner.put("/api/hours", json=overlap)).status_code == 422
    assert (await owner.post("/api/services", json={"name": "X", "price_type": "fixed"})).status_code == 422
    assert (await owner.post("/api/services", json={"name": "Haircut"})).status_code == 409
    assert (await owner.put("/api/business/logo", files={"file": ("x.png", b"<svg onload=alert(1)>")})).status_code == 422
    assert (await owner.put("/api/business/logo", files={"file": ("x.png", b"\x89PNG123")})).status_code == 204
    assert (await owner.get("/api/business/logo")).content == b"\x89PNG123"


async def test_staff_and_dashboard_booking(owner):
    from datetime import date, timedelta
    created = await owner.post("/api/staff", json={"name": "Dr. Mehta", "service_ids": [1], "hours": [{"weekday": d, "start_time": "11:00", "end_time": "13:00"} for d in range(7)]})
    staff = created.json()
    assert created.status_code == 201 and staff["service_ids"] == [1]
    updated = await owner.put(f"/api/staff/{staff['id']}", json={**{k: staff[k] for k in ("name", "service_ids", "hours")}, "title": "Stylist"})
    assert updated.json()["title"] == "Stylist"
    day = (date.today() + timedelta(days=3)).isoformat()
    slots = (await owner.get("/api/appointments/slots", params={"service_id": 1, "day": day, "staff_id": staff["id"]})).json()
    assert len(slots) == 4
    body = {"service_id": 1, "staff_id": staff["id"], "starts_at": slots[0]["starts_at"], "phone": "+919822222222", "name": "Walk-in"}
    booked = await owner.post("/api/appointments", json=body)
    assert booked.status_code == 201, booked.text
    assert (await owner.post("/api/appointments", json=body)).status_code == 409
    moved = await owner.post(f"/api/appointments/{booked.json()['id']}/move", json={"staff_id": staff["id"], "starts_at": slots[2]["starts_at"]})
    assert moved.status_code == 200
    assert (await owner.delete(f"/api/staff/{staff['id']}")).status_code == 409
    assert (await owner.patch(f"/api/appointments/{booked.json()['id']}", json={"status": "completed"})).json()["status"] == "completed"
    assert (await owner.patch(f"/api/appointments/{booked.json()['id']}", json={"status": "cancelled"})).status_code == 409


async def test_erasing_a_customer(owner, chat):
    await chat.say("book haircut tomorrow 5 pm")
    await chat.say("Rahul")
    await chat.say("yes")
    await chat.send_file("id.txt", b"private", "text/plain")
    async with SessionLocal() as session:
        path = await session.scalar(select(Message.media_path).where(Message.media_path.is_not(None)))
    from app.services import files
    assert files.resolve(path).is_file()
    assert (await owner.delete("/api/customers/1")).status_code == 204
    assert not files.resolve(path).exists() and await count(Customer) == await count(Message) == await count(Appointment) == 0


async def test_csv_export_is_safe(owner, chat):
    await chat.say("=HYPERLINK(1) how much is a haircut?")
    async with SessionLocal() as session:
        await session.execute(text("UPDATE leads SET requirement = '=1+1'"))
        await session.commit()
    assert "'=1+1" in (await owner.get("/api/leads.csv")).text


async def test_media_download_is_private_and_not_executable(owner, chat):
    await chat.send_file("page.html", b"<script>alert(1)</script>hello there", "text/html")
    async with SessionLocal() as session:
        message_id = await session.scalar(select(Message.id).where(Message.media_path.is_not(None)))
    response = await owner.get(f"/api/conversations/messages/{message_id}/media")
    assert response.headers["content-type"] == "application/octet-stream" and "attachment" in response.headers["content-disposition"]


async def test_health(owner):
    assert (await owner.get("/health")).json()["status"] == "ok"
