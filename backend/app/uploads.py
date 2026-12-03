"""Creating captures and storing their audio, shared by the phone's API
(app/api/device.py) and browser capture (app/api/web_capture.py). Both follow
the same idempotency rules (spec 7.1). ``device_id`` is None for the browser."""

from datetime import datetime

from fastapi import HTTPException, Request, Response, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import settings_store
from app.captures import audio_extension, emit, set_tags
from app.engines import LOCAL_WHISPER
from app.jobs import enqueue_transcription
from app.ids import is_ulid, new_ulid, ulid_time
from app.models import Asset, Capture
from app.storage import UploadTooLarge


class CaptureMetaIn(BaseModel):
    recorded_at: AwareDatetime
    recorded_tz: str | None = Field(default=None, max_length=64)
    duration_ms: int | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    meta_updated_at: AwareDatetime


async def own_capture(session: AsyncSession, capture_id: str, device_id: str | None) -> Capture | None:
    """The capture if this writer created it, None if it does not exist yet."""
    if not is_ulid(capture_id):
        raise HTTPException(422, "Capture id must be a ULID")
    capture = await session.get(Capture, capture_id)
    if capture is not None and capture.device_id != device_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Capture belongs to another device")
    return capture


def new_capture(session: AsyncSession, capture_id: str, device_id: str | None) -> Capture:
    capture = Capture(
        id=capture_id,
        kind="audio",
        device_id=device_id,
        recorded_at=ulid_time(capture_id),
        status="awaiting_audio",
        tags=[],
        assets=[],
    )
    session.add(capture)
    emit(session, "capture.created", capture_id, kind="audio", device_id=device_id)
    return capture


async def put_metadata(
    session: AsyncSession,
    capture_id: str,
    device_id: str | None,
    body: CaptureMetaIn,
    response: Response,
) -> dict:
    """Create or update metadata. Idempotent; an older meta_updated_at than stored is ignored."""
    capture = await own_capture(session, capture_id, device_id)
    created = capture is None
    if created:
        capture = new_capture(session, capture_id, device_id)
        response.status_code = status.HTTP_201_CREATED
    elif capture.status == "purged":
        # Deleted for good on the web: acknowledge, so the client stops retrying.
        return {"id": capture_id, "status": capture.status, "applied": False}
    elif capture.meta_updated_at is not None and body.meta_updated_at <= capture.meta_updated_at:
        return {"id": capture_id, "status": capture.status, "applied": False}

    changed = {}
    for field in ("recorded_at", "recorded_tz", "duration_ms", "description"):
        value = getattr(body, field)
        if field == "description" and value is not None:
            value = value.strip() or None
        if getattr(capture, field) != value:
            setattr(capture, field, value)
            changed[field] = value.isoformat() if isinstance(value, datetime) else value
    capture.meta_updated_at = body.meta_updated_at
    await set_tags(session, capture, body.tags)
    if changed and not created:
        source = "device" if device_id else "web"
        emit(session, "capture.updated", capture_id, fields=sorted(changed), source=source)
    await session.commit()
    return {"id": capture_id, "status": capture.status, "applied": True}


async def put_audio(
    request: Request,
    session: AsyncSession,
    capture_id: str,
    device_id: str | None,
    content_type: str | None,
    sha256: str | None,
    response: Response,
) -> dict:
    """Raw body upload. Same checksum again: 200 and nothing changes. Different: 409."""
    mime, ext = audio_extension(content_type)
    expected = (sha256 or "").strip().lower()
    if len(expected) != 64:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "X-Content-SHA256 header required")

    capture = await own_capture(session, capture_id, device_id)
    if capture is not None and capture.status == "purged":
        return {"id": capture_id, "status": capture.status, "sha256": expected}
    existing = capture.asset("original") if capture else None
    if existing is not None:
        return _existing_audio(existing, expected)

    settings = request.app.state.settings
    store = request.app.state.audio_store
    try:
        staged = await store.stage(request.stream(), settings.max_upload_bytes)
    except UploadTooLarge:
        raise HTTPException(413, "Audio too large")
    if staged.sha256 != expected:
        store.discard(staged.temp_path)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Checksum mismatch")

    try:
        if capture is None:
            capture = new_capture(session, capture_id, device_id)
        asset = Asset(
            id=new_ulid(),
            capture_id=capture_id,
            role="original",
            mime=mime,
            size_bytes=staged.size,
            sha256=staged.sha256,
            storage_key=store.storage_key(capture_id, ext),
            key_id=store.key_id,
        )
        session.add(asset)
        # Flush first: a concurrent upload of the same capture fails here, before
        # any file is moved into place.
        await session.flush()
    except IntegrityError:
        store.discard(staged.temp_path)
        await session.rollback()
        session.expunge_all()
        capture = await session.get(Capture, capture_id)
        existing = capture.asset("original") if capture else None
        if existing is None:
            raise
        return _existing_audio(existing, expected)

    store.commit(staged, asset.storage_key)
    capture.status = "ready"
    emit(session, "capture.audio_ready", capture_id, mime=mime, size_bytes=staged.size, duration_ms=capture.duration_ms)
    # Spec 8.4: only the local engine ever runs automatically.
    values = await settings_store.load(session, settings)
    if values["auto_transcribe"]:
        await enqueue_transcription(session, capture, LOCAL_WHISPER, values["default_model"], None, "auto")
    await session.commit()
    response.status_code = status.HTTP_201_CREATED
    return {"id": capture_id, "status": capture.status, "sha256": staged.sha256}


def _existing_audio(asset: Asset, expected: str) -> dict:
    if asset.sha256 != expected:
        raise HTTPException(status.HTTP_409_CONFLICT, "Capture already has different audio")
    return {"id": asset.capture_id, "status": "ready", "sha256": asset.sha256}
