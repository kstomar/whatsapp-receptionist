import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import analytics, appointments, auth, business, conversations, customers, integrations, knowledge, simulator, templates, webhook
from app.api.deps import Session
from app.config import get_config
from app.queue import close_redis, get_redis
from app.services.google_calendar import CalendarError


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = get_config()
    config.validate_secrets()
    logging.basicConfig(level=config.log_level)
    yield
    await close_redis()


app = FastAPI(title="AI WhatsApp Receptionist", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
api = APIRouter(prefix="/api")
for module in (auth, conversations, customers, appointments, business, knowledge, templates, integrations, analytics, simulator):
    api.include_router(module.router)
app.include_router(api)
app.include_router(webhook.router)


@app.exception_handler(CalendarError)
async def calendar_unavailable(request: Request, error: CalendarError):
    return JSONResponse({"detail": str(error)}, status_code=502)


@app.get("/health", tags=["health"])
async def health(session: Session):
    await session.execute(text("SELECT 1"))
    redis = await get_redis()
    await redis.ping()
    worker = await redis.exists("arq:queue:health-check")
    return {"status": "ok", "worker": "ok" if worker else "not running"}
