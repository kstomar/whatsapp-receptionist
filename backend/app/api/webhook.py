import hmac

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.api.deps import Session
from app.services.intake import InvalidSignature, receive
from app.services.settings import get_integration

router = APIRouter(tags=["webhook"])


@router.get("/webhook/whatsapp", response_class=PlainTextResponse)
async def verify(request: Request, session: Session):
    """Meta calls this once when the webhook address is saved."""
    query, config = request.query_params, await get_integration(session, "whatsapp")
    expected = config["verify_token"]
    if query.get("hub.mode") != "subscribe" or not expected or not hmac.compare_digest(
            query.get("hub.verify_token", "").encode(), expected.encode()):
        raise HTTPException(403, "Verification failed")
    return query.get("hub.challenge", "")


@router.post("/webhook/whatsapp")
async def incoming(request: Request, session: Session):
    config = await get_integration(session, "whatsapp")
    if config["mode"] != "live":
        raise HTTPException(503, "WhatsApp is in simulator mode")
    body = await request.body()
    if len(body) > 3_000_000:  # Meta's documented maximum
        raise HTTPException(413, "Payload too large")
    try:
        await receive(session, body, request.headers.get("x-hub-signature-256"))
    except InvalidSignature:
        raise HTTPException(401, "Invalid signature") from None
    return {"status": "ok"}
