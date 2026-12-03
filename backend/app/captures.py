"""Capture logic shared by the device and manage APIs."""

import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Capture, Event, Tag, Transcript

MAX_TAGS = 30
_TAG_RE = re.compile(r"^\w[\w:.-]{0,39}$")

# Content-Type -> file extension of the stored original.
AUDIO_TYPES = {
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/aac": "aac",
    "audio/webm": "webm",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}


def emit(session: AsyncSession, type_: str, capture_id: str | None = None, **data) -> None:
    """Add an outbox event; it commits (or rolls back) with the change it describes."""
    session.add(Event(type=type_, capture_id=capture_id, data=data))


def normalize_tags(names: list[str]) -> list[str]:
    result: list[str] = []
    for raw in names:
        name = raw.strip().lower()
        if not name:
            continue
        if not _TAG_RE.match(name):
            raise HTTPException(422, f"Invalid tag {raw!r}")
        if name not in result:
            result.append(name)
    if len(result) > MAX_TAGS:
        raise HTTPException(422, "Too many tags")
    return result


async def set_tags(session: AsyncSession, capture: Capture, names: list[str]) -> None:
    """Replace the capture's tags, creating new tags on first use."""
    wanted = normalize_tags(names)
    existing = {
        tag.name: tag
        for tag in await session.scalars(select(Tag).where(Tag.name.in_(wanted)))
    }
    tags = []
    for name in wanted:
        tag = existing.get(name)
        if tag is None:
            tag = Tag(name=name)
            session.add(tag)
        tags.append(tag)

    before = {tag.name for tag in capture.tags}
    after = set(wanted)
    capture.tags = tags
    for name in sorted(after - before):
        emit(session, "capture.tagged", capture.id, tag=name)
    for name in sorted(before - after):
        emit(session, "capture.untagged", capture.id, tag=name)


def audio_extension(content_type: str | None) -> tuple[str, str]:
    """Returns (mime, ext) or raises 415."""
    mime = (content_type or "").split(";")[0].strip().lower()
    ext = AUDIO_TYPES.get(mime)
    if ext is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Unsupported audio type {mime!r}")
    return mime, ext


SNIPPET_CHARS = 280


def transcript_summary(t: Transcript | None) -> dict | None:
    if t is None:
        return None
    text = t.edited_text or t.text
    return {
        "id": t.id,
        "text": text[:SNIPPET_CHARS],
        "truncated": len(text) > SNIPPET_CHARS,
        "language": t.language or t.detected_language,
        "low_confidence": t.low_confidence,
    }


def capture_json(
    capture: Capture, transcript: Transcript | None = None, transcribing: bool = False
) -> dict:
    """``transcript``: the preferred one, if the caller loaded it."""
    original = capture.asset("original")
    return {
        "id": capture.id,
        "kind": capture.kind,
        "device_id": capture.device_id,
        "recorded_at": capture.recorded_at.isoformat(),
        "recorded_tz": capture.recorded_tz,
        "duration_ms": capture.duration_ms,
        "description": capture.description,
        "tags": [tag.name for tag in capture.tags],
        "status": capture.status,
        "audio": (
            {"mime": original.mime, "size_bytes": original.size_bytes}
            if original
            else None
        ),
        "transcript": transcript_summary(transcript),
        "transcribing": transcribing,
        "deleted_at": capture.deleted_at.isoformat() if capture.deleted_at else None,
        "created_at": capture.created_at.isoformat(),
        "updated_at": capture.updated_at.isoformat(),
    }
