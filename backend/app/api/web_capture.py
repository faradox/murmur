"""PUT /api/captures/{id}[/audio]: recording in the browser (spec 3.1, 7.2).
Same rules as the phone's API; these captures have no device and the browser
may only write captures it created itself (device_id null)."""

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.db import get_session
from app.uploads import CaptureMetaIn, put_audio, put_metadata

router = APIRouter(dependencies=[Depends(current_user)], tags=["manage"])


@router.put("/captures/{capture_id}")
async def put_capture(
    capture_id: str,
    body: CaptureMetaIn,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    return await put_metadata(session, capture_id, None, body, response)


@router.put("/captures/{capture_id}/audio")
async def put_capture_audio(
    capture_id: str,
    request: Request,
    response: Response,
    content_type: str | None = Header(default=None),
    x_content_sha256: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    return await put_audio(request, session, capture_id, None, content_type, x_content_sha256, response)
