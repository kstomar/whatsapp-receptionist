from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.security import read_token

COOKIE = "receptionist_session"
Session = Annotated[AsyncSession, Depends(get_session)]


async def current_user(request: Request, session: Session) -> User:
    claims = read_token(request.cookies.get(COOKIE, ""))
    user = await session.get(User, claims[0]) if claims else None
    if user is None or not user.is_active or user.token_version != claims[1]:
        raise HTTPException(401, "Please sign in")
    # Browsers cannot send this header cross-site without CORS permission, which is never granted.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "dashboard":
        raise HTTPException(403, "Missing X-Requested-With header")
    return user


async def owner_only(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "owner":
        raise HTTPException(403, "Only the owner can do this")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def as_dict(record, *exclude: str, **extra) -> dict:
    data = {}
    for column in inspect(type(record)).columns.keys():
        if column not in exclude:
            value = getattr(record, column)
            if isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, time):
                value = value.strftime("%H:%M")
            elif isinstance(value, (date, datetime)):
                value = value.isoformat()
            data[column] = value
    return data | extra


async def find(session: AsyncSession, model, record_id):
    record = await session.get(model, record_id)
    if record is None:
        raise HTTPException(404, "Not found")
    return record


def apply(record, data) -> None:
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(record, name, value)
