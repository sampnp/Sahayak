"""Password hashing, login tokens (JWT) and candidate link tokens."""

import secrets
from datetime import timedelta

import bcrypt
import jwt

from sahayak.config import Settings
from sahayak.db import utcnow


def hash_password(password: str) -> str:
    """Hash a password with bcrypt. The salt is stored inside the hash."""
    # bcrypt only looks at the first 72 bytes; newer versions refuse longer input.
    password_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    password_bytes = password.encode("utf-8")[:72]
    return bcrypt.checkpw(password_bytes, password_hash.encode("utf-8"))


def create_access_token(recruiter_id: int, settings: Settings) -> str:
    """A signed token that says "this is recruiter N" until it expires."""
    expires_at = utcnow() + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": str(recruiter_id), "exp": expires_at}
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> int | None:
    """Return the recruiter id, or None if the token is invalid or expired."""
    try:
        payload = jwt.decode(
            token, settings.jwt_secret.get_secret_value(), algorithms=[settings.jwt_algorithm]
        )
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def new_link_token() -> str:
    """32 random bytes, URL-safe: impossible to guess."""
    return secrets.token_urlsafe(32)
