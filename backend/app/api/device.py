"""/api/device/*: the phone's API (spec 7.1). Device token auth, not behind the web login."""

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SCOPE_CAPTURE_WRITE,
    current_device,
    hash_secret,
    new_device_token,
    normalize_pairing_code,
    require_scope,
)
from app.captures import emit
from app.db import get_session, utcnow
from app.ids import new_ulid
from app.models import Device, PairingCode, Tag
from app.uploads import CaptureMetaIn, own_capture, put_audio, put_metadata

router = APIRouter(prefix="/device", tags=["device"])


class PairIn(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    name: str = Field(min_length=1, max_length=80)
    client_info: dict = Field(default_factory=dict)


@router.post("/pair")
async def pair(body: PairIn, request: Request, session: AsyncSession = Depends(get_session)):
    client = request.client.host if request.client else "unknown"
    if not request.app.state.pair_limiter.allow(client):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts")

    code_hash = hash_secret(normalize_pairing_code(body.code))
    code = await session.scalar(select(PairingCode).where(PairingCode.code_hash == code_hash))
    now = utcnow()
    if code is None or code.used_at is not None or code.expires_at < now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired pairing code")

    token = new_device_token()
    device = Device(
        id=new_ulid(),
        name=body.name.strip(),
        token_hash=hash_secret(token),
        scopes=SCOPE_CAPTURE_WRITE,
        client_info=body.client_info,
        last_used_at=now,
    )
    code.used_at = now
    session.add(device)
    await session.commit()
    return {"device_id": device.id, "name": device.name, "scopes": device.scopes.split(), "token": token}


@router.get("/me")
async def me(device: Device = Depends(current_device)):
    return {"device_id": device.id, "name": device.name, "scopes": device.scopes.split()}


@router.get("/tags")
async def tags(
    device: Device = Depends(current_device), session: AsyncSession = Depends(get_session)
):
    rows = await session.scalars(select(Tag).order_by(Tag.name))
    return {"tags": [{"name": t.name, "color": t.color} for t in rows]}


@router.put("/captures/{capture_id}")
async def put_capture(
    capture_id: str,
    body: CaptureMetaIn,
    response: Response,
    device: Device = Depends(current_device),
    session: AsyncSession = Depends(get_session),
):
    require_scope(device, SCOPE_CAPTURE_WRITE)
    return await put_metadata(session, capture_id, device.id, body, response)


@router.put("/captures/{capture_id}/audio")
async def put_capture_audio(
    capture_id: str,
    request: Request,
    response: Response,
    content_type: str | None = Header(default=None),
    x_content_sha256: str | None = Header(default=None),
    device: Device = Depends(current_device),
    session: AsyncSession = Depends(get_session),
):
    require_scope(device, SCOPE_CAPTURE_WRITE)
    return await put_audio(
        request, session, capture_id, device.id, content_type, x_content_sha256, response
    )


@router.delete("/captures/{capture_id}")
async def delete_capture(
    capture_id: str,
    device: Device = Depends(current_device),
    session: AsyncSession = Depends(get_session),
):
    """Discard on the phone: moves the note to the trash (restorable for 30 days).
    Idempotent; a capture the server never saw is fine too."""
    require_scope(device, SCOPE_CAPTURE_WRITE)
    capture = await own_capture(session, capture_id, device.id)
    if capture is None:
        return {"id": capture_id, "status": "absent"}
    if capture.deleted_at is None:
        capture.deleted_at = utcnow()
        emit(session, "capture.deleted", capture_id, source="device")
        await session.commit()
    return {"id": capture_id, "status": "trashed" if capture.status != "purged" else "purged"}
