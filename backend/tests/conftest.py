import asyncio
import os
import tempfile

from cryptography.fernet import Fernet

SLOT = os.environ.get("TEST_SLOT", "0")
PG = os.environ.get("TEST_PG", "test:test@127.0.0.1:55432")
REDIS = os.environ.get("TEST_REDIS", "127.0.0.1:56379")
os.environ.update(
    DATABASE_URL=f"postgresql+asyncpg://{PG}/receptionist_test_{SLOT}", REDIS_URL=f"redis://{REDIS}/{SLOT}",
    SECRET_KEY="test-secret-key-that-is-long-enough-123", ENCRYPTION_KEY=Fernet.generate_key().decode(),
    OWNER_EMAIL="owner@example.com", OWNER_PASSWORD="owner-password", EMBEDDING_PROVIDER="hash",
    STORAGE_DIR=tempfile.mkdtemp(prefix="receptionist-test-"))

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
from arq.worker import Worker  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import worker  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, BusinessSettings, Service, WorkingHours  # noqa: E402
from app.queue import get_redis  # noqa: E402
from app.services.settings import bootstrap  # noqa: E402

HEADERS = {"X-Requested-With": "dashboard"}
PHONE = "919800000001"


@pytest.fixture(scope="session", autouse=True)
async def database():
    admin = await asyncpg.connect(f"postgresql://{PG}/postgres")
    await admin.execute(f"DROP DATABASE IF EXISTS receptionist_test_{SLOT} WITH (FORCE)")
    await admin.execute(f"CREATE DATABASE receptionist_test_{SLOT}")
    await admin.close()
    process = await asyncio.create_subprocess_exec(os.sys.executable, "-m", "alembic", "upgrade", "head")
    assert await process.wait() == 0
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def clean(database):
    async with SessionLocal() as session:
        await session.execute(text(f"TRUNCATE {', '.join(t.name for t in Base.metadata.sorted_tables)} RESTART IDENTITY CASCADE"))
        await session.commit()
        await bootstrap(session)
        business = await session.get(BusinessSettings, 1)
        business.name, business.address = "Glow Studio", "12 MG Road, Indore"
        business.min_notice_minutes = 0
        session.add(WorkingHours(weekday=6, start_time=__import__("datetime").time(10), end_time=__import__("datetime").time(18)))
        session.add_all([
            Service(name="Haircut", description="Wash, cut and style", price_type="fixed", price_min=500, price_approved=True, duration_minutes=30, aliases=["hair cut", "बाल कटवाना"]),
            Service(name="Facial", description="", price_type="from", price_min=1200, price_approved=True, duration_minutes=60, aliases=["फेशियल"]),
            Service(name="Bridal Makeup", description="", price_type="fixed", price_min=25000, price_approved=False, duration_minutes=120, aliases=[]),
        ])
        await session.commit()
    await (await get_redis()).flushdb()


async def drain():
    """Run queued background jobs until none are left."""
    runner = Worker(functions=worker.WorkerSettings.functions, redis_pool=await get_redis(), burst=True, poll_delay=0.01,
                    max_tries=60, keep_result=0, handle_signals=False)
    await runner.main()


@pytest.fixture
async def anonymous():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers=HEADERS) as client:
        yield client


@pytest.fixture
async def owner(anonymous):
    response = await anonymous.post("/api/auth/login", json={"email": "owner@example.com", "password": "owner-password"})
    assert response.status_code == 200, response.text
    return anonymous


class Chat:
    """A customer on WhatsApp, talking through the simulator."""

    def __init__(self, client, phone=PHONE):
        self.client, self.phone, self.seen, self.last = client, phone, 0, []

    async def _new(self) -> str:
        await drain()
        data = (await self.client.get(f"/api/simulator/chat/{self.phone}")).json()
        self.state = data
        self.last = [m for m in data["messages"] if m["id"] > self.seen and m["direction"] == "out"]
        self.seen = max((m["id"] for m in data["messages"]), default=0)
        return "\n".join(m["body"] for m in self.last)

    async def say(self, message: str, **extra) -> str:
        response = await self.client.post("/api/simulator/messages", json={"phone": self.phone, "text": message, **extra})
        assert response.status_code == 200, response.text
        return await self._new()

    def option(self, index: int = 0) -> dict:
        return [o for m in self.last for o in m["payload"].get("options", [])][index]

    async def tap(self, option: dict | int = 0) -> str:
        option = self.option(option) if isinstance(option, int) else option
        response = await self.client.post("/api/simulator/messages", json={"phone": self.phone, "tap": {"id": option["id"], "title": option["title"]}})
        assert response.status_code == 200, response.text
        return await self._new()

    async def send_file(self, name: str, data: bytes, mime: str, **form) -> str:
        response = await self.client.post("/api/simulator/files", files={"file": (name, data, mime)}, data={"phone": self.phone, **form})
        assert response.status_code == 200, response.text
        return await self._new()


@pytest.fixture
def chat(owner):
    return Chat(owner)
