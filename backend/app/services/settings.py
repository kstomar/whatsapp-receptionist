"""Business configuration, services, integrations and the facts derived from them."""
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_config
from app.models import BusinessSettings, Integration, Service, Staff, User, WorkingHours
from app.security import decrypt, encrypt, hash_password

SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}

INTEGRATIONS = {
    "whatsapp": {
        "config": {"mode": "simulator", "phone_number_id": "", "business_account_id": "", "graph_version": "v26.0"},
        "secrets": ["access_token", "app_secret", "verify_token"],
    },
    "llm": {
        "config": {
            "provider": "mock", "base_url": "",
            "understanding_model": "claude-haiku-5-5", "reply_model": "claude-sonnet-5-6",
            # USD per million tokens; used only for the cost page. Check your provider's current prices.
            "understanding_input_price": 0.10, "understanding_output_price": 0.50,
            "reply_input_price": 2.0, "reply_output_price": 10.0,
        },
        "secrets": ["api_key"],
    },
    "transcription": {
        "config": {"provider": "mock", "base_url": "https://api.openai.com/v1", "model": "", "price_per_minute": 0.0},
        "secrets": ["api_key"],
    },
    "google_calendar": {
        "config": {"enabled": False, "calendar_id": ""},
        "secrets": ["service_account_json"],
    },
    "crm": {"config": {"enabled": False, "webhook_url": ""}, "secrets": ["signing_secret"]},
}


async def get_business(session: AsyncSession) -> BusinessSettings:
    business = await session.get(BusinessSettings, 1)
    if business is None:
        raise RuntimeError("Business settings are missing: run python -m app.bootstrap")
    return business


async def get_integration(session: AsyncSession, key: str) -> dict:
    """Merged defaults, stored config and decrypted secrets. Never return this from an API."""
    spec = INTEGRATIONS[key]
    row = await session.get(Integration, key)
    secrets = decrypt(row.secrets) if row else {}
    return {**spec["config"], **(row.config if row else {}), **{name: secrets.get(name, "") for name in spec["secrets"]}}


async def save_integration(session: AsyncSession, key: str, config: dict, secrets: dict) -> None:
    """Blank secrets keep the stored value; None clears it."""
    spec = INTEGRATIONS[key]
    row = await session.get(Integration, key)
    if row is None:
        row = Integration(key=key, config={}, secrets="")
        session.add(row)
    row.config = {**spec["config"], **row.config, **{k: v for k, v in config.items() if k in spec["config"]}}
    stored = decrypt(row.secrets)
    for name in spec["secrets"]:
        if name in secrets:
            if secrets[name] is None:
                stored.pop(name, None)
            elif secrets[name].strip():
                stored[name] = secrets[name].strip()
    row.secrets = encrypt(stored)


async def active_services(session: AsyncSession) -> list[Service]:
    return list(await session.scalars(select(Service).where(Service.is_active).order_by(Service.id)))


def money(amount: Decimal, currency: str) -> str:
    amount = Decimal(amount)
    value = f"{amount:,.0f}" if amount == amount.to_integral() else f"{amount:,.2f}"
    return f"{SYMBOLS.get(currency, currency + ' ')}{value}"


def approved_amounts(service: Service) -> list[Decimal]:
    if not service.price_approved or service.price_type in ("on_request", "free"):
        return []
    values = [service.price_min]
    if service.price_type == "range":
        values.append(service.price_max)
    return [Decimal(value) for value in values if value is not None]


def price_label(service: Service, currency: str, language: str = "en") -> str:
    """The only place a price becomes text. Unapproved prices are never shown."""
    ask = {"en": "price on request", "hi": "कीमत के लिए टीम से पूछें", "hinglish": "price team se confirm hoga"}
    if service.price_approved and service.price_type == "free":
        return {"en": "free", "hi": "निःशुल्क", "hinglish": "free"}[language]
    amounts = approved_amounts(service)
    if not amounts:
        return ask[language]
    low = money(amounts[0], currency)
    if service.price_type == "range" and len(amounts) == 2:
        return f"{low} – {money(amounts[1], currency)}"
    if service.price_type == "from":
        return {"en": f"from {low}", "hi": f"{low} से शुरू", "hinglish": f"{low} se shuru"}[language]
    return low


def local_now(business: BusinessSettings) -> datetime:
    return datetime.now(ZoneInfo(business.timezone))


async def bootstrap(session: AsyncSession) -> None:
    """Idempotent first-run data: settings row, default hours, one bookable calendar, the owner login."""
    from datetime import time

    config = get_config()
    if await session.get(BusinessSettings, 1) is None:
        session.add(BusinessSettings(id=1))
        for weekday in range(6):
            session.add(WorkingHours(weekday=weekday, start_time=time(10), end_time=time(18)))
        session.add(Staff(name="Main calendar"))
    if await session.scalar(select(User.id).where(User.role == "owner").limit(1)) is None:
        if len(config.owner_password) < 10:
            raise RuntimeError("OWNER_PASSWORD must be at least 10 characters for the first start.")
        session.add(User(email=config.owner_email.lower(), name="Owner", role="owner",
                         password_hash=hash_password(config.owner_password)))
    await session.commit()
