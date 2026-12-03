"""Running transcription jobs in the worker (spec 8). The engine does the work
in a thread; this module handles the job, the policy checks and the result."""

import asyncio
import io
import logging
import time
from dataclasses import dataclass, field
from typing import BinaryIO, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.captures import emit
from app.crypto import DecryptionError
from app.engines import ENGINES, policy_for
from app.ids import new_ulid
from app.jobs import TRANSCRIBE, claim, fail
from app.models import Capture, Job, Transcript
from app.storage import AudioStore

log = logging.getLogger(__name__)


@dataclass
class EngineResult:
    text: str
    language: str | None
    segments: list[dict] = field(default_factory=list)


class Engine(Protocol):
    def transcribe(
        self, audio: BinaryIO, model: str, language: str | None, detect_languages: tuple[str, ...]
    ) -> EngineResult: ...

    def unload(self) -> None:
        """Frees memory while the worker is idle."""


class Skip(Exception):
    """The job cannot run and retrying will not help (capture gone, private, ...)."""


def read_audio(store: AudioStore, storage_key: str) -> io.BytesIO:
    """The decrypted audio, in memory only: no plaintext on disk."""
    encrypted = store.open(storage_key)
    return io.BytesIO(b"".join(encrypted.read()))


async def _prepare(session: AsyncSession, job: Job, store: AudioStore) -> tuple[io.BytesIO, str | None]:
    capture = await session.get(Capture, job.capture_id)
    if capture is None or capture.status == "purged":
        raise Skip("capture no longer exists")
    asset = capture.asset("original")
    if asset is None:
        raise Skip("capture has no audio")
    info = ENGINES.get(job.payload.get("engine"))
    if info is None:
        raise Skip(f"unknown engine {job.payload.get('engine')!r}")
    policy = policy_for(capture)
    # Checked again here (spec 8.5): a "local only" tag added after queueing still wins.
    if info.runs_off_server and not policy.cloud_allowed:
        raise Skip("a tag on this note keeps it on the server")
    try:
        audio = read_audio(store, asset.storage_key)
    except (OSError, DecryptionError) as exc:
        raise Skip(f"audio unreadable: {exc}") from exc
    return audio, job.payload.get("language") or policy.language


async def _save(session: AsyncSession, job: Job, result: EngineResult, requested: str | None, ms: int) -> None:
    capture = await session.get(Capture, job.capture_id)
    if capture is None or capture.status == "purged":
        job.status = "done"
        job.last_error = "capture deleted during transcription"
        return
    has_preferred = await session.scalar(
        select(Transcript.id).where(Transcript.capture_id == capture.id, Transcript.preferred)
    )
    transcript = Transcript(
        id=new_ulid(),
        capture_id=capture.id,
        engine=job.payload["engine"],
        model=job.payload["model"],
        language=requested,
        detected_language=result.language,
        text=result.text,
        segments=result.segments,
        preferred=has_preferred is None,
        # Whisper writes Tunisian as Modern Standard Arabic (spec 8.3).
        low_confidence=(requested or result.language) == "ar",
        processing_ms=ms,
    )
    session.add(transcript)
    emit(
        session,
        "transcript.created",
        capture.id,
        transcript_id=transcript.id,
        engine=transcript.engine,
        model=transcript.model,
        language=transcript.language or transcript.detected_language,
    )
    if transcript.preferred:
        emit(session, "transcript.preferred", capture.id, transcript_id=transcript.id)
    job.status = "done"
    job.locked_at = None
    job.last_error = None


async def process_next(
    sessionmaker: async_sessionmaker,
    store: AudioStore,
    engines: dict[str, Engine],
    detect_languages: tuple[str, ...],
) -> bool:
    """Runs one due job. False when there was nothing to do."""
    async with sessionmaker() as session:
        job = await claim(session)
        if job is None:
            return False
        job_id = job.id
        try:
            if job.type != TRANSCRIBE:
                raise Skip(f"unknown job type {job.type!r}")
            engine = engines.get(job.payload.get("engine"))
            if engine is None:
                raise Skip(f"engine {job.payload.get('engine')!r} not available in this worker")
            audio, language = await _prepare(session, job, store)
        except Skip as exc:
            fail(job, str(exc), retry=False)
            await session.commit()
            log.info("Job %s skipped: %s", job_id, exc)
            return True
        await session.commit()

    started = time.monotonic()
    error = None
    try:
        result = await asyncio.to_thread(
            engine.transcribe, audio, job.payload["model"], language, detect_languages
        )
    except Exception as exc:  # the engine's own errors are many and varied
        log.exception("Job %s failed", job_id)
        error = f"{type(exc).__name__}: {exc}"
    finally:
        audio.close()
    ms = int((time.monotonic() - started) * 1000)

    async with sessionmaker() as session:
        job = await session.get(Job, job_id)
        if error is not None:
            fail(job, error)
        else:
            await _save(session, job, result, language, ms)
            log.info("Job %s done in %d ms", job_id, ms)
        await session.commit()
    return True
