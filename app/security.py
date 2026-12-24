"""Passwords, login tokens, and finding out who is making a request."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlmodel import Session

from app.config import get_settings
from app.db import get_session
from app.models import User

ALGORITHM = "HS256"
password_hasher = PasswordHash.recommended()
# Checked when an email doesn't exist, so both kinds of failed login take the same time.
DUMMY_HASH = password_hasher.hash("no-such-user")


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def password_matches(password: str, password_hash: str | None) -> bool:
    matches = password_hasher.verify(password, password_hash or DUMMY_HASH)
    return matches and password_hash is not None


def create_token(user_id: UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": now, "exp": now + timedelta(days=settings.token_days)}
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def user_from_token(session: Session, token: str) -> User | None:
    """Return the token's user, or None if it is invalid, altered or expired."""
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        user_id = UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
    return session.get(User, user_id)


def current_user(
    session: Annotated[Session, Depends(get_session)],
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> User:
    user = user_from_token(session, credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing, invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]
