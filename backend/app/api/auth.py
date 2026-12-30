from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.api.deps import COOKIE, CurrentUser, Session, apply, as_dict, find, owner_only
from app.config import get_config
from app.models import User
from app.queue import hit_limit
from app.security import create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY = hash_password("not a real password")


class Login(BaseModel):
    email: str
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    current: str
    new: str = Field(min_length=10, max_length=200)


class NewUser(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=200)
    role: Literal["owner", "staff"] = "staff"


class UserUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    role: Literal["owner", "staff"] | None = None
    is_active: bool | None = None


def public(user: User) -> dict:
    return as_dict(user, "password_hash", "token_version")


def set_cookie(response: Response, user: User) -> None:
    config = get_config()
    response.set_cookie(COOKIE, create_token(user.id, user.token_version), max_age=config.session_hours * 3600,
                        httponly=True, secure=config.cookie_secure, samesite="lax")


@router.post("/login")
async def login(data: Login, request: Request, response: Response, session: Session):
    email = data.email.strip().lower()
    address = request.client.host if request.client else "unknown"
    if await hit_limit(f"login:{email}", 10, 900) or await hit_limit(f"login-ip:{address}", 100, 900):
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
    user = await session.scalar(select(User).where(User.email == email))
    valid = verify_password(user.password_hash if user else _DUMMY, data.password)
    if not valid or user is None or not user.is_active:
        raise HTTPException(401, "Wrong email or password")
    set_cookie(response, user)
    return public(user)


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(COOKIE)


@router.get("/me")
async def me(user: CurrentUser):
    return public(user)


@router.post("/password")
async def change_password(data: PasswordChange, user: CurrentUser, response: Response, session: Session):
    if not verify_password(user.password_hash, data.current):
        raise HTTPException(400, "Current password is wrong")
    user.password_hash = hash_password(data.new)
    user.token_version += 1  # signs out every other session
    await session.commit()
    set_cookie(response, user)
    return public(user)


@router.get("/users", dependencies=[Depends(owner_only)])
async def list_users(session: Session):
    return [public(u) for u in await session.scalars(select(User).order_by(User.id))]


@router.post("/users", dependencies=[Depends(owner_only)], status_code=201)
async def create_user(data: NewUser, session: Session):
    if await session.scalar(select(User.id).where(User.email == data.email.lower())):
        raise HTTPException(409, "This email already has a login")
    user = User(email=data.email.lower(), name=data.name, role=data.role, password_hash=hash_password(data.password))
    session.add(user)
    await session.commit()
    return public(user)


@router.patch("/users/{user_id}")
async def update_user(user_id: int, data: UserUpdate, session: Session, owner: User = Depends(owner_only)):
    if user_id == owner.id and (data.role == "staff" or data.is_active is False):
        raise HTTPException(400, "You cannot remove your own access")
    user = await find(session, User, user_id)
    apply(user, data)
    if data.is_active is False:
        user.token_version += 1
    await session.commit()
    return public(user)
