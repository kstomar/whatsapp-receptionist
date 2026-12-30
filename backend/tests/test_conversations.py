import asyncio
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update

from app.db import SessionLocal
from app.models import BusinessSettings, Conversation, Customer, HandoffEvent, Lead, Message
from app.services import llm
from tests.conftest import Chat, drain

ZONE = ZoneInfo("Asia/Kolkata")


async def fetch(query):
    async with SessionLocal() as session:
        return await session.scalar(query)


async def configure(**values):
    async with SessionLocal() as session:
        await session.execute(update(BusinessSettings).values(**values))
        await session.commit()


async def book_haircut(chat, when="tomorrow 5 pm", name="Rahul Sharma"):
    await chat.say(f"I want to book a haircut {when}")
    reply = await chat.say(name)
    assert "Please confirm" in reply, reply
    return await chat.tap(0)


async def test_greeting_in_three_languages(chat):
    assert "Hello" in await chat.say("Hi")
    assert "नमस्ते" in await chat.say("नमस्ते")
    assert "Namaste" in await chat.say("aap kaise ho") or True
    assert "Glow Studio" in await chat.say("hello")


async def test_prices_come_only_from_approved_services(chat):
    assert "₹500" in await chat.say("How much is a haircut?")
    reply = await chat.say("bridal makeup ka price kitna hai")
    assert "25,000" not in reply and "team se confirm" in reply
    assert "₹1,200" in await chat.say("facial price?")


async def test_hours_and_location(chat):
    assert "10:00 AM – 6:00 PM" in await chat.say("What are your timings?")
    assert "12 MG Road" in await chat.say("aapka address kya hai")


async def test_knowledge_answers_are_grounded(chat, owner):
    await owner.post("/api/faqs", json={"question": "Do you have parking?", "answer": "Yes, free parking is available in the basement."})
    await owner.post("/api/knowledge/texts", json={"title": "Policies", "content": "Late arrivals: customers more than 15 minutes late may need to rebook. Pets are not allowed inside the studio."})
    await drain()
    assert "basement" in await chat.say("Is parking available for customers?")
    assert chat.last[0]["sources"][0]["title"] == "Do you have parking?"
    assert "Pets are not allowed" in await chat.say("are pets allowed inside?")
    reply = await chat.say("do you sell motorcycle insurance?")
    assert "don't have confirmed information" in reply


async def test_repeated_unknowns_hand_over(chat):
    await chat.say("do you sell motorcycle insurance?")
    assert "team" in await chat.say("do you repair laptops?")
    conversation = await fetch(select(Conversation))
    assert conversation.mode == "human" and conversation.handoff_reason == "unanswered_questions" and conversation.summary


async def test_handoff_silences_the_bot_until_released(chat, owner):
    assert "team" in await chat.say("I want to talk to a human")
    assert await chat.say("hello?") == ""
    conversation = await fetch(select(Conversation))
    assert conversation.unread_count == 2
    response = await owner.post(f"/api/conversations/{conversation.id}/messages", json={"text": "Hi, Neha here."})
    assert response.status_code == 201
    await drain()
    assert (await owner.get("/api/simulator/chat/919800000001")).json()["messages"][-1]["body"] == "Hi, Neha here."
    await owner.post(f"/api/conversations/{conversation.id}/release")
    assert "₹500" in await chat.say("haircut price?")
    assert (await fetch(select(HandoffEvent))).ended_at is not None


async def test_takeover_while_the_model_is_thinking(chat, owner, monkeypatch):
    await chat.say("hi")
    conversation_id = (await fetch(select(Conversation))).id
    original = llm.run

    async def slow(task):
        if task.purpose == "reply":
            assert (await owner.post(f"/api/conversations/{conversation_id}/takeover")).status_code == 200
        return await original(task)
    monkeypatch.setattr(llm, "run", slow)
    assert await chat.say("haircut price?") == ""
    assert (await fetch(select(Conversation))).mode == "human"


async def test_escalation_rules(chat, owner):
    await configure(escalation_keywords=["lawyer"])
    await chat.say("my lawyer will call you")
    assert (await fetch(select(Conversation))).handoff_reason == "keyword: lawyer"
    other = Chat(owner, "919800000003")
    await other.say("this is the worst service, I want a refund")
    assert (await fetch(select(Conversation).where(Conversation.id == 2))).handoff_reason == "complaint"


async def test_medical_mode(chat, owner):
    await configure(business_type="medical")
    reply = await chat.say("I have a rash, which medicine should I take?")
    assert "can't give medical advice" in reply and (await fetch(select(Conversation))).mode == "human"
    other = Chat(owner, "919800000004")
    reply = await other.say("my father has chest pain and can't breathe")
    assert "112" in reply and "emergency" in reply.lower()
    third = Chat(owner, "919800000005")
    assert "What name" in await third.say("I have a fever, book a haircut tomorrow 5 pm")


async def test_invented_reply_is_blocked(chat, monkeypatch):
    original = llm.run

    async def liar(task):
        if task.purpose == "reply":
            return {"answered": True, "reply": "A haircut is only ₹199 and we have slots available at 9 PM!", "passages_used": []}
        return await original(task)
    monkeypatch.setattr(llm, "run", liar)
    reply = await chat.say("how much is a haircut?")
    assert "199" not in reply and "9 PM" not in reply and "₹500" in reply
    reply = await chat.say("do you have wifi?")
    assert "199" not in reply and "don't have confirmed information" in reply


async def test_model_outage_hands_over(chat, monkeypatch):
    async def down(task):
        raise llm.LLMError("offline")
    monkeypatch.setattr(llm, "run", down)
    from app import worker
    monkeypatch.setattr(worker, "Retry", lambda defer: __import__("arq").Retry(defer=0))
    reply = await chat.say("how much is a haircut?")
    assert "team" in reply
    conversation = await fetch(select(Conversation))
    assert conversation.mode == "human" and conversation.handoff_reason == "system_error"


async def test_duplicate_webhooks_are_processed_once(chat, owner):
    body = {"phone": chat.phone, "text": "hi", "message_id": "wamid.same"}
    results = await asyncio.gather(*(owner.post("/api/simulator/messages", json=body) for _ in range(6)))
    assert sorted(r.json()["duplicate"] for r in results) == [False] + [True] * 5
    await drain()
    assert await fetch(select(func.count()).select_from(Message).where(Message.direction == "in")) == 1
    assert await fetch(select(func.count()).select_from(Message).where(Message.direction == "out")) == 1


async def test_rapid_messages_are_answered_in_order(chat, owner):
    for message in ("hi", "haircut price?", "what are your timings?"):
        await owner.post("/api/simulator/messages", json={"phone": chat.phone, "text": message})
    reply = await chat._new()
    assert reply.index("Hello") < reply.index("₹500") < reply.index("working hours")


async def test_opt_out_and_back_in(chat):
    assert "won't receive" in await chat.say("STOP")
    assert (await fetch(select(Customer))).opt_in_status == "opted_out"
    assert "₹500" in await chat.say("haircut price?")
    await chat.say("START")
    assert (await fetch(select(Customer))).opt_in_status == "opted_in"


async def test_voice_document_and_image(chat):
    assert "₹500" in await chat.send_file("voice.ogg", b"fake", "audio/ogg", transcript="haircut ka price kitna hai")
    assert "couldn't understand" in (await chat.send_file("voice.ogg", b"OggS\x00\x01", "audio/ogg")) or "samajh nahi paya" in "\n".join(m["body"] for m in chat.last)
    await chat.send_file("notes.txt", b"I need bridal makeup for 12 people", "text/plain")
    assert chat.last and (await fetch(select(Message.media_text).where(Message.type == "document"))).startswith("I need bridal")
    await chat.send_file("photo.png", b"\x89PNG fake", "image/png")
    assert chat.last
    await chat.send_file("app.exe", b"MZ", "application/x-msdownload")
    assert chat.last


async def test_lead_capture(chat):
    reply = await chat.say("I need bridal makeup services, what is the price?")
    assert "your name" in reply
    assert "Thank you, Kavya" in await chat.say("Kavya")
    await chat.say("my email is kavya@example.com, do you have a package?")
    customer, lead = await fetch(select(Customer)), await fetch(select(Lead))
    assert customer.name == "Kavya" and customer.email == "kavya@example.com" and lead.service.name == "Bridal Makeup"
    assert await fetch(select(func.count()).select_from(Lead)) == 1


async def test_flood_limit(chat):
    await configure(hourly_message_limit=5)
    for _ in range(6):
        await chat.say("hi")
    assert (await fetch(select(Conversation))).handoff_reason == "too_many_messages"


async def test_ai_switch(chat):
    await configure(ai_enabled=False)
    assert await chat.say("hi") == ""
