"""/api/tags*: tag management (spec 5, 6.2, 6.3)."""

import re

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.captures import emit, normalize_tags
from app.db import get_session
from app.models import Capture, Tag, capture_tags

router = APIRouter(dependencies=[Depends(current_user)], tags=["manage"])

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_LANGUAGES = {"de", "en", "ar", "fr"}


class TagIn(BaseModel):
    name: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, max_length=16)
    language: str | None = Field(default=None, max_length=8)
    cloud_allowed: bool | None = None


class MergeIn(BaseModel):
    into: int


def _tag_json(tag: Tag, count: int = 0) -> dict:
    return {
        "id": tag.id,
        "name": tag.name,
        "color": tag.color,
        "language": tag.language,
        "cloud_allowed": tag.cloud_allowed,
        "count": count,
    }


def _clean_name(raw: str) -> str:
    names = normalize_tags([raw])
    if not names:
        raise HTTPException(422, "Tag name required")
    return names[0]


def _apply(tag: Tag, body: TagIn) -> None:
    fields = body.model_fields_set
    if "color" in fields:
        if body.color and not _COLOR_RE.match(body.color):
            raise HTTPException(422, "Color must be #rrggbb")
        tag.color = body.color or None
    if "language" in fields:
        if body.language and body.language not in _LANGUAGES:
            raise HTTPException(422, f"Language must be one of {sorted(_LANGUAGES)}")
        tag.language = body.language or None
    if "cloud_allowed" in fields and body.cloud_allowed is not None:
        tag.cloud_allowed = body.cloud_allowed


async def _tag_or_404(session: AsyncSession, tag_id: int) -> Tag:
    tag = await session.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such tag")
    return tag


async def _count(session: AsyncSession, tag_id: int) -> int:
    return await session.scalar(
        select(func.count())
        .select_from(capture_tags)
        .join(Capture, Capture.id == capture_tags.c.capture_id)
        .where(capture_tags.c.tag_id == tag_id, Capture.deleted_at.is_(None))
    )


@router.get("/tags")
async def list_tags(session: AsyncSession = Depends(get_session)):
    """All tags with the number of (not trashed) notes carrying them."""
    counts = dict(
        (
            await session.execute(
                select(capture_tags.c.tag_id, func.count())
                .join(Capture, Capture.id == capture_tags.c.capture_id)
                .where(Capture.deleted_at.is_(None))
                .group_by(capture_tags.c.tag_id)
            )
        ).all()
    )
    rows = await session.scalars(select(Tag).order_by(Tag.name))
    return {"tags": [_tag_json(t, counts.get(t.id, 0)) for t in rows]}


@router.post("/tags", status_code=status.HTTP_201_CREATED)
async def create_tag(body: TagIn, session: AsyncSession = Depends(get_session)):
    name = _clean_name(body.name or "")
    if await session.scalar(select(Tag).where(Tag.name == name)):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Tag {name!r} exists")
    tag = Tag(name=name, cloud_allowed=True)
    _apply(tag, body)
    session.add(tag)
    await session.commit()
    return _tag_json(tag)


@router.patch("/tags/{tag_id}")
async def update_tag(tag_id: int, body: TagIn, session: AsyncSession = Depends(get_session)):
    tag = await _tag_or_404(session, tag_id)
    if "name" in body.model_fields_set and body.name is not None:
        name = _clean_name(body.name)
        if name != tag.name:
            if await session.scalar(select(Tag).where(Tag.name == name)):
                raise HTTPException(
                    status.HTTP_409_CONFLICT, f"Tag {name!r} exists; merge instead"
                )
            emit(session, "tag.renamed", old=tag.name, new=name)
            tag.name = name
    _apply(tag, body)
    await session.commit()
    return _tag_json(tag, await _count(session, tag.id))


@router.delete("/tags/{tag_id}")
async def delete_tag(tag_id: int, session: AsyncSession = Depends(get_session)):
    """Removes the tag from every note; the notes themselves stay."""
    tag = await _tag_or_404(session, tag_id)
    emit(session, "tag.deleted", name=tag.name)
    await session.execute(delete(capture_tags).where(capture_tags.c.tag_id == tag.id))
    await session.delete(tag)
    await session.commit()
    return {"id": tag_id, "deleted": True}


@router.post("/tags/{tag_id}/merge")
async def merge_tag(tag_id: int, body: MergeIn, session: AsyncSession = Depends(get_session)):
    """Every note tagged with this tag gets the target tag instead; this tag goes."""
    source = await _tag_or_404(session, tag_id)
    target = await _tag_or_404(session, body.into)
    if source.id == target.id:
        raise HTTPException(422, "Cannot merge a tag into itself")
    already = select(capture_tags.c.capture_id).where(capture_tags.c.tag_id == target.id)
    await session.execute(
        insert(capture_tags).from_select(
            ["capture_id", "tag_id"],
            select(capture_tags.c.capture_id, literal(target.id)).where(
                capture_tags.c.tag_id == source.id,
                capture_tags.c.capture_id.not_in(already),
            ),
        )
    )
    await session.execute(delete(capture_tags).where(capture_tags.c.tag_id == source.id))
    emit(session, "tag.merged", source=source.name, target=target.name)
    await session.delete(source)
    await session.commit()
    return _tag_json(target, await _count(session, target.id))
