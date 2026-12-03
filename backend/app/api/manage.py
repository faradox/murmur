"""/api/captures*: the manage UI's capture API (spec 7.2). Web login by AUTH_MODE
(app.auth.current_user); tags and devices live in their own modules."""

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.captures import capture_json, emit, set_tags
from app.crypto import DecryptionError
from app.db import get_session, utcnow
from app.jobs import ACTIVE, TRANSCRIBE
from app.models import Capture, Job, Tag, Transcript, capture_tags
from app.trash import purge_capture

router = APIRouter(dependencies=[Depends(current_user)], tags=["manage"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
DAY_LIMIT = 500


class CapturePatch(BaseModel):
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=30)


def local_date(capture: Capture) -> date:
    """The calendar day of the recording, in the timezone it was recorded in."""
    try:
        tz = ZoneInfo(capture.recorded_tz) if capture.recorded_tz else timezone.utc
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone.utc
    return capture.recorded_at.astimezone(tz).date()


def _utc_window(first: date, last: date) -> tuple[datetime, datetime]:
    """UTC bounds that contain every local day from first to last in any timezone."""
    start = datetime.combine(first - timedelta(days=1), time(), timezone.utc)
    end = datetime.combine(last + timedelta(days=2), time(), timezone.utc)
    return start, end


async def _capture_or_404(
    session: AsyncSession, capture_id: str, trashed: bool = False
) -> Capture:
    capture = await session.get(Capture, capture_id)
    if (
        capture is None
        or capture.status == "purged"
        or (capture.deleted_at is not None) != trashed
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such capture")
    return capture


def _filter(
    query: Select, tags: list[str], tag_mode: str, q: str | None, inbox: bool, device: str | None
) -> Select:
    names = [t.strip().lower() for t in tags if t.strip()]
    if names and tag_mode == "or":
        query = query.where(
            Capture.id.in_(
                select(capture_tags.c.capture_id)
                .join(Tag, Tag.id == capture_tags.c.tag_id)
                .where(Tag.name.in_(names))
            )
        )
    else:
        for name in names:
            query = query.where(
                Capture.id.in_(
                    select(capture_tags.c.capture_id)
                    .join(Tag, Tag.id == capture_tags.c.tag_id)
                    .where(Tag.name == name)
                )
            )
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        in_transcript = select(Transcript.capture_id).where(
            Transcript.preferred,
            func.coalesce(Transcript.edited_text, Transcript.text).ilike(pattern, escape="\\"),
        )
        query = query.where(
            or_(Capture.description.ilike(pattern, escape="\\"), Capture.id.in_(in_transcript))
        )
    if inbox:
        query = query.where(
            Capture.description.is_(None),
            ~Capture.id.in_(select(capture_tags.c.capture_id)),
        )
    if device:
        query = query.where(Capture.device_id == device)
    return query


async def _render(session: AsyncSession, captures: list[Capture]) -> list[dict]:
    """capture_json plus the preferred transcript and whether one is being made,
    in two queries for the whole page."""
    ids = [c.id for c in captures]
    if not ids:
        return []
    preferred = {
        t.capture_id: t
        for t in await session.scalars(
            select(Transcript).where(Transcript.capture_id.in_(ids), Transcript.preferred)
        )
    }
    busy = set(
        await session.scalars(
            select(Job.capture_id).where(
                Job.capture_id.in_(ids), Job.type == TRANSCRIBE, Job.status.in_(ACTIVE)
            )
        )
    )
    return [capture_json(c, preferred.get(c.id), c.id in busy) for c in captures]


@router.get("/captures")
async def list_captures(
    before: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    tags: list[str] = Query(default=[]),
    tag_mode: str = Query(default="and", pattern="^(and|or)$"),
    q: str | None = Query(default=None, max_length=200),
    inbox: bool = False,
    trash: bool = False,
    device: str | None = None,
    day: date | None = None,
    session: AsyncSession = Depends(get_session),
):
    """Newest first. Page with ?before=<id of the last item>; ULIDs sort by time.
    ?day=YYYY-MM-DD returns that whole local day without paging."""
    query = select(Capture).where(Capture.status != "purged")
    if trash:
        query = query.where(Capture.deleted_at.is_not(None))
    else:
        query = query.where(Capture.deleted_at.is_(None))
    query = _filter(query, tags, tag_mode, q, inbox, device)

    if day is not None:
        start, end = _utc_window(day, day)
        query = query.where(Capture.recorded_at >= start, Capture.recorded_at < end)
        rows = await session.scalars(query.order_by(Capture.id.desc()).limit(DAY_LIMIT))
        items = await _render(session, [c for c in rows if local_date(c) == day])
        return {"captures": items, "next": None}

    if before:
        query = query.where(Capture.id < before)
    rows = list(await session.scalars(query.order_by(Capture.id.desc()).limit(limit + 1)))
    items = await _render(session, rows[:limit])
    return {"captures": items, "next": items[-1]["id"] if len(rows) > limit else None}


@router.get("/captures/calendar")
async def calendar(
    month: str = Query(pattern=_MONTH_RE.pattern), session: AsyncSession = Depends(get_session)
):
    """Per local day of the month: number of notes and total duration."""
    year, mon = (int(part) for part in _MONTH_RE.match(month).groups())
    if not 1 <= mon <= 12:
        raise HTTPException(422, "Invalid month")
    first = date(year, mon, 1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    start, end = _utc_window(first, last)
    rows = await session.scalars(
        select(Capture).where(
            Capture.deleted_at.is_(None),
            Capture.status != "purged",
            Capture.recorded_at >= start,
            Capture.recorded_at < end,
        )
    )
    days: dict[str, dict] = {}
    for capture in rows:
        day = local_date(capture)
        if day.year != year or day.month != mon:
            continue
        entry = days.setdefault(day.isoformat(), {"count": 0, "duration_ms": 0})
        entry["count"] += 1
        entry["duration_ms"] += capture.duration_ms or 0
    return {"month": month, "days": days}


@router.get("/captures/{capture_id}")
async def get_capture(capture_id: str, session: AsyncSession = Depends(get_session)):
    return (await _render(session, [await _capture_or_404(session, capture_id)]))[0]


@router.patch("/captures/{capture_id}")
async def patch_capture(
    capture_id: str, body: CapturePatch, session: AsyncSession = Depends(get_session)
):
    capture = await _capture_or_404(session, capture_id)
    fields = body.model_fields_set
    if "description" in fields:
        description = (body.description or "").strip() or None
        if description != capture.description:
            capture.description = description
            emit(session, "capture.updated", capture_id, fields=["description"], source="web")
    if "tags" in fields:
        await set_tags(session, capture, body.tags or [])
    # Web edits win over later phone metadata that was based on an older state.
    capture.meta_updated_at = utcnow()
    await session.commit()
    await session.refresh(capture)
    return (await _render(session, [capture]))[0]


@router.delete("/captures/{capture_id}")
async def delete_capture(
    capture_id: str,
    request: Request,
    permanent: bool = False,
    session: AsyncSession = Depends(get_session),
):
    """Move to the trash; ?permanent=true purges a capture that is already in it."""
    if permanent:
        capture = await _capture_or_404(session, capture_id, trashed=True)
        await purge_capture(session, request.app.state.audio_store, capture)
    else:
        capture = await _capture_or_404(session, capture_id)
        capture.deleted_at = utcnow()
        emit(session, "capture.deleted", capture_id)
    await session.commit()
    return {"id": capture_id, "status": capture.status}


@router.post("/captures/{capture_id}/restore")
async def restore_capture(capture_id: str, session: AsyncSession = Depends(get_session)):
    capture = await _capture_or_404(session, capture_id, trashed=True)
    capture.deleted_at = None
    emit(session, "capture.restored", capture_id)
    await session.commit()
    await session.refresh(capture)
    return (await _render(session, [capture]))[0]


@router.get("/captures/{capture_id}/audio")
async def get_audio(
    capture_id: str, request: Request, session: AsyncSession = Depends(get_session)
):
    capture = await session.get(Capture, capture_id)
    # Trashed notes stay playable, so the trash view can tell them apart.
    if capture is None or capture.status == "purged":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such capture")
    asset = capture.asset("original")
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No audio yet")
    try:
        encrypted = request.app.state.audio_store.open(asset.storage_key)
    except (OSError, DecryptionError) as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Audio unreadable") from exc

    size = encrypted.size
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
    start, end = 0, size
    range_header = request.headers.get("range")
    match = _RANGE_RE.match(range_header or "")
    if range_header and match and size > 0:
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last) + 1, size) if last else size
        elif last:
            start = max(size - int(last), 0)
        if start >= size or start >= end:
            raise HTTPException(
                416,
                headers={"Content-Range": f"bytes */{size}"},
            )
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{size}"
        code = status.HTTP_206_PARTIAL_CONTENT
    else:
        code = status.HTTP_200_OK
    headers["Content-Length"] = str(end - start)
    return StreamingResponse(
        encrypted.read(start, end), status_code=code, media_type=asset.mime, headers=headers
    )
