"""Transcription API (spec 7.2, 8): engines, settings, transcribe, transcripts, jobs."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import settings_store
from app.auth import current_user
from app.captures import emit
from app.db import get_session
from app.engines import ENGINES, LANGUAGES, LOCAL_WHISPER, engine_json, policy_for
from app.jobs import enqueue_transcription, job_json
from app.models import Capture, Job, Transcript

router = APIRouter(dependencies=[Depends(current_user)], tags=["manage"])


class TranscribeIn(BaseModel):
    engine: str | None = None
    model: str | None = None
    # None: tag policy, then auto-detection among the configured languages.
    language: str | None = None


class TranscriptPatch(BaseModel):
    preferred: bool | None = None
    edited_text: str | None = Field(default=None, max_length=200_000)


class SettingsPatch(BaseModel):
    auto_transcribe: bool | None = None
    default_model: str | None = None


def transcript_json(t: Transcript) -> dict:
    return {
        "id": t.id,
        "capture_id": t.capture_id,
        "engine": t.engine,
        "model": t.model,
        "language": t.language,
        "detected_language": t.detected_language,
        "text": t.text,
        "edited_text": t.edited_text,
        "segments": t.segments,
        "preferred": t.preferred,
        "low_confidence": t.low_confidence,
        "processing_ms": t.processing_ms,
        "created_at": t.created_at.isoformat(),
    }


async def _capture(session: AsyncSession, capture_id: str) -> Capture:
    capture = await session.get(Capture, capture_id)
    if capture is None or capture.status == "purged":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such capture")
    return capture


@router.get("/engines")
async def engines(request: Request, session: AsyncSession = Depends(get_session)):
    values = await settings_store.load(session, request.app.state.settings)
    return {
        "engines": [engine_json(info, values["default_model"]) for info in ENGINES.values()],
        "languages": LANGUAGES,
        "detect_languages": list(request.app.state.settings.detect_languages),
    }


@router.get("/settings")
async def get_settings(request: Request, session: AsyncSession = Depends(get_session)):
    return await settings_store.load(session, request.app.state.settings)


@router.patch("/settings")
async def patch_settings(
    body: SettingsPatch, request: Request, session: AsyncSession = Depends(get_session)
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    model = changes.get("default_model")
    if model is not None and model not in ENGINES[LOCAL_WHISPER].models:
        raise HTTPException(422, f"Unknown model {model!r}")
    await settings_store.save(session, changes)
    await session.commit()
    return await settings_store.load(session, request.app.state.settings)


@router.post("/captures/{capture_id}/transcripts", status_code=status.HTTP_202_ACCEPTED)
async def transcribe(
    capture_id: str, body: TranscribeIn, request: Request, session: AsyncSession = Depends(get_session)
):
    capture = await _capture(session, capture_id)
    if capture.asset("original") is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The audio has not arrived yet")
    policy = policy_for(capture)
    name = body.engine or (policy.engine if policy.engine in ENGINES else LOCAL_WHISPER)
    info = ENGINES.get(name)
    if info is None:
        raise HTTPException(422, f"Unknown engine {name!r}")
    if info.runs_off_server and not policy.cloud_allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "A tag on this note keeps it on the server")
    values = await settings_store.load(session, request.app.state.settings)
    model = body.model or values["default_model"]
    if model not in info.models:
        raise HTTPException(422, f"Unknown model {model!r}")
    if body.language is not None and body.language not in LANGUAGES:
        raise HTTPException(422, f"Unknown language {body.language!r}")
    job = await enqueue_transcription(session, capture, name, model, body.language, "web")
    await session.commit()
    return job_json(job)


@router.post("/transcribe-missing", status_code=status.HTTP_202_ACCEPTED)
async def transcribe_missing(request: Request, session: AsyncSession = Depends(get_session)):
    """Queues the default local transcription for every note with audio and no
    transcript (e.g. notes recorded before auto-transcribe existed)."""
    values = await settings_store.load(session, request.app.state.settings)
    has_transcript = select(Transcript.capture_id)
    captures = await session.scalars(
        select(Capture).where(
            Capture.status == "ready",
            Capture.deleted_at.is_(None),
            Capture.id.not_in(has_transcript),
        )
    )
    queued = 0
    for capture in captures:
        job = await enqueue_transcription(
            session, capture, LOCAL_WHISPER, values["default_model"], None, "backfill"
        )
        queued += job in session.new  # not when the same job was already waiting
    await session.commit()
    return {"queued": queued}


@router.get("/captures/{capture_id}/transcripts")
async def list_transcripts(capture_id: str, session: AsyncSession = Depends(get_session)):
    await _capture(session, capture_id)
    rows = await session.scalars(
        select(Transcript)
        .where(Transcript.capture_id == capture_id)
        .order_by(Transcript.created_at.desc())
    )
    return {"transcripts": [transcript_json(t) for t in rows]}


@router.patch("/transcripts/{transcript_id}")
async def patch_transcript(
    transcript_id: str, body: TranscriptPatch, session: AsyncSession = Depends(get_session)
):
    transcript = await session.get(Transcript, transcript_id)
    if transcript is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such transcript")
    fields = body.model_fields_set
    if "edited_text" in fields:
        edited = (body.edited_text or "").strip() or None
        # Saving the original text unchanged is not an edit.
        transcript.edited_text = None if edited == transcript.text else edited
        emit(session, "transcript.edited", transcript.capture_id, transcript_id=transcript.id)
    if body.preferred and not transcript.preferred:
        others = await session.scalars(
            select(Transcript).where(
                Transcript.capture_id == transcript.capture_id, Transcript.preferred
            )
        )
        for other in others:
            other.preferred = False
        transcript.preferred = True
        emit(session, "transcript.preferred", transcript.capture_id, transcript_id=transcript.id)
    await session.commit()
    return transcript_json(transcript)


@router.delete("/transcripts/{transcript_id}")
async def delete_transcript(transcript_id: str, session: AsyncSession = Depends(get_session)):
    """If it was the preferred one, the newest remaining transcript takes over."""
    transcript = await session.get(Transcript, transcript_id)
    if transcript is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such transcript")
    was_preferred = transcript.preferred
    capture_id = transcript.capture_id
    await session.delete(transcript)
    await session.flush()
    if was_preferred:
        newest = await session.scalar(
            select(Transcript)
            .where(Transcript.capture_id == capture_id)
            .order_by(Transcript.created_at.desc())
            .limit(1)
        )
        if newest is not None:
            newest.preferred = True
            emit(session, "transcript.preferred", capture_id, transcript_id=newest.id)
    await session.commit()
    return {"id": transcript_id, "deleted": True}


@router.get("/jobs")
async def list_jobs(capture: str, session: AsyncSession = Depends(get_session)):
    rows = await session.scalars(
        select(Job).where(Job.capture_id == capture).order_by(Job.id.desc()).limit(20)
    )
    return {"jobs": [job_json(j) for j in rows]}
