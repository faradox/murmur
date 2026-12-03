"""/api/devices*: paired devices and pairing codes (spec 4.1, 7.2)."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, format_pairing_code, hash_secret, new_pairing_code
from app.db import get_session, utcnow
from app.models import Device, PairingCode

router = APIRouter(dependencies=[Depends(current_user)], tags=["manage"])


@router.get("/devices")
async def list_devices(session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(select(Device).order_by(Device.created_at.desc()))
    return {
        "devices": [
            {
                "id": d.id,
                "name": d.name,
                "scopes": d.scopes.split(),
                "created_at": d.created_at.isoformat(),
                "last_used_at": d.last_used_at.isoformat(),
                "revoked_at": d.revoked_at.isoformat() if d.revoked_at else None,
            }
            for d in rows
        ]
    }


@router.post("/devices/pairing", status_code=status.HTTP_201_CREATED)
async def create_pairing_code(request: Request, session: AsyncSession = Depends(get_session)):
    """A single-use code the phone types in to pair (valid a few minutes)."""
    now = utcnow()
    await session.execute(delete(PairingCode).where(PairingCode.expires_at < now))
    code = new_pairing_code()
    expires_at = now + timedelta(seconds=request.app.state.settings.pairing_code_ttl_seconds)
    session.add(PairingCode(code_hash=hash_secret(code), expires_at=expires_at))
    await session.commit()
    return {"code": format_pairing_code(code), "expires_at": expires_at.isoformat()}


@router.delete("/devices/{device_id}")
async def revoke_device(device_id: str, session: AsyncSession = Depends(get_session)):
    device = await session.get(Device, device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such device")
    if device.revoked_at is None:
        device.revoked_at = utcnow()
        await session.commit()
    return {"id": device.id, "revoked_at": device.revoked_at.isoformat()}
