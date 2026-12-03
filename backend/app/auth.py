"""Two ways in (spec section 4):

- Devices: an opaque bearer token from pairing, stored hashed, 90 day idle expiry.
- The manage UI, by AUTH_MODE (config.py): "proxy" = a reverse proxy login
  (e.g. Authelia via nginx) that sets Remote-User plus a shared
  proxy secret; "basic" = HTTP Basic auth checked here; "none" = no login.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, utcnow
from app.models import Device

SCOPE_CAPTURE_WRITE = "capture:write"

_CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_LENGTH = 8
# Typed codes: accept the usual look-alikes.
_CODE_FIXES = str.maketrans({"I": "1", "L": "1", "O": "0"})
# Writing last_used_at on every request is pointless; once an hour is plenty.
_LAST_USED_RESOLUTION = timedelta(hours=1)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_device_token() -> str:
    return secrets.token_urlsafe(32)


def new_pairing_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


def format_pairing_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def normalize_pairing_code(raw: str) -> str:
    return "".join(c for c in raw.upper() if c.isalnum()).translate(_CODE_FIXES)


async def current_device(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Device:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing device token")

    device = await session.scalar(
        select(Device).where(Device.token_hash == hash_secret(token.strip()))
    )
    settings = request.app.state.settings
    now = utcnow()
    if (
        device is None
        or device.revoked_at is not None
        or now - device.last_used_at > timedelta(days=settings.device_token_idle_days)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Device token invalid or expired")

    if now - device.last_used_at > _LAST_USED_RESOLUTION:
        device.last_used_at = now
        await session.commit()
    return device


def require_scope(device: Device, scope: str) -> None:
    if scope not in device.scopes.split():
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Device lacks scope {scope}")


async def current_user(request: Request) -> str:
    """The manage API's user, by AUTH_MODE."""
    settings = request.app.state.settings
    if settings.auth_mode == "none":
        return settings.allowed_user or "local"
    if settings.auth_mode == "basic":
        return _basic_user(request, settings)
    return _proxy_user(request, settings)


def _proxy_user(request: Request, settings) -> str:
    """As vouched for by the reverse proxy (e.g. nginx + Authelia)."""
    if not settings.proxy_secret:
        # Only reachable in development: Settings.validate() refuses production without it.
        return "dev"
    sent = request.headers.get("x-proxy-secret", "")
    if not hmac.compare_digest(sent.encode(), settings.proxy_secret.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not via the proxy")
    user = request.headers.get("remote-user", "")
    if not user or user != settings.allowed_user:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed")
    return user


def _basic_user(request: Request, settings) -> str:
    """HTTP Basic auth. The 401 carries WWW-Authenticate, so the browser asks
    once and then sends the login with every same-origin request."""
    challenge = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Login required",
        headers={"WWW-Authenticate": 'Basic realm="murmur", charset="UTF-8"'},
    )
    scheme, _, encoded = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic" or not encoded:
        raise challenge
    try:
        user, sep, password = base64.b64decode(encoded.strip(), validate=True).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        raise challenge from None
    password_ok = hmac.compare_digest(password.encode(), settings.manage_password.encode())
    user_ok = not settings.allowed_user or hmac.compare_digest(user.encode(), settings.allowed_user.encode())
    if not sep or not (password_ok and user_ok):
        raise challenge
    return user or "local"
