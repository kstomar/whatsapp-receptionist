import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_config

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except Argon2Error:
        return False


def create_token(user_id: int, version: int) -> str:
    config = get_config()
    expires = datetime.now(UTC) + timedelta(hours=config.session_hours)
    return jwt.encode({"sub": str(user_id), "ver": version, "exp": expires}, config.secret_key, algorithm="HS256")


def read_token(token: str) -> tuple[int, int] | None:
    try:
        claims = jwt.decode(token, get_config().secret_key, algorithms=["HS256"])
        return int(claims["sub"]), int(claims["ver"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def encrypt(data: dict) -> str:
    return Fernet(get_config().encryption_key.encode()).encrypt(json.dumps(data).encode()).decode()


def decrypt(token: str) -> dict:
    if not token:
        return {}
    try:
        return json.loads(Fernet(get_config().encryption_key.encode()).decrypt(token.encode()))
    except InvalidToken as error:
        raise RuntimeError("Stored credentials cannot be decrypted: ENCRYPTION_KEY has changed.") from error


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def signature_valid(body: bytes, header: str | None, secret: str) -> bool:
    if not secret or not header:
        return False
    return hmac.compare_digest(sign(body, secret).encode(), header.encode())
