import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.database import Database

from database import get_db
from models import UserDoc

logger = logging.getLogger("pyrex.auth")

_DEV_DEFAULT_SECRET = "pyrex-dev-secret-change-in-production-9f8e7d6c"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

bearer_scheme = HTTPBearer(auto_error=False)


def get_secret_key() -> str:
    """Return JWT signing key; refuse weak/default secrets when PYREX_ENV=production."""
    env_mode = os.getenv("PYREX_ENV", "development").strip().lower()
    configured = os.getenv("PYREX_SECRET_KEY", "").strip()
    if env_mode == "production":
        if not configured or configured == _DEV_DEFAULT_SECRET or len(configured) < 32:
            raise RuntimeError(
                "PYREX_SECRET_KEY must be set to a strong (>=32 char) secret when PYREX_ENV=production."
            )
        return configured
    if not configured:
        return _DEV_DEFAULT_SECRET
    return configured


def validate_auth_config() -> None:
    """Validate authentication secrets at startup (fail-closed in production)."""
    key = get_secret_key()
    if key == _DEV_DEFAULT_SECRET:
        logger.warning(
            "Using development JWT secret key. Set a strong PYREX_SECRET_KEY and PYREX_ENV=production before deploying."
        )


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt (rejects >72-byte passwords cleanly)."""
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("Password must be 72 bytes or fewer.")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(encoded, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash without crashing on invalid inputs."""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72 or not hashed_password:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed_password.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, email: str) -> str:
    """Create a signed HS256 JWT access token for a user."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, get_secret_key(), algorithm=ALGORITHM)


def _decode_user_from_credentials(
    credentials: HTTPAuthorizationCredentials | None, db: Database[dict[str, Any]]
) -> UserDoc | None:
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    try:
        payload = jwt.decode(
            credentials.credentials,
            get_secret_key(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        token_type = payload.get("type")
        if token_type is not None and token_type != "access":
            return None
        user_id = int(payload.get("sub", ""))
    except (jwt.PyJWTError, ValueError, TypeError):
        return None

    doc = db["users"].find_one({"id": user_id})
    if doc is None:
        return None
    return UserDoc.model_validate(doc)


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Database[dict[str, Any]] = Depends(get_db),
) -> UserDoc | None:
    """Return the authenticated UserDoc if a valid Bearer token is present, else None."""
    return _decode_user_from_credentials(credentials, db)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Database[dict[str, Any]] = Depends(get_db),
) -> UserDoc:
    """Require a valid Bearer JWT and return the authenticated UserDoc, else raise 401."""
    user = _decode_user_from_credentials(credentials, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
