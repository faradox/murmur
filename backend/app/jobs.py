"""The job queue (spec 6.1): rows in ``jobs``, claimed by the worker with
``SELECT ... FOR UPDATE SKIP LOCKED``."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import Capture, Job

TRANSCRIBE = "transcribe"
ACTIVE = ("queued", "running")
MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(hours=1)


async def enqueue_transcription(
    session: AsyncSession,
    capture: Capture,
    engine: str,
    model: str,
    language: str | None,
    source: str,
) -> Job:
    """Queues a transcription unless the same one is already waiting or running.
    The caller commits (together with the change that triggered it)."""
    payload = {"engine": engine, "model": model, "language": language}
    active = await session.scalars(
        select(Job).where(
            Job.type == TRANSCRIBE, Job.capture_id == capture.id, Job.status.in_(ACTIVE)
        )
    )
    for job in active:
        if all(job.payload.get(k) == v for k, v in payload.items()):
            return job
    job = Job(
        type=TRANSCRIBE,
        capture_id=capture.id,
        payload={**payload, "source": source},
        status="queued",
        attempts=0,
        run_after=utcnow(),
    )
    session.add(job)
    return job


async def claim(session: AsyncSession) -> Job | None:
    """The oldest due job, marked running and committed; None when idle."""
    now = utcnow()
    job = await session.scalar(
        select(Job)
        .where(Job.status == "queued", Job.run_after <= now)
        .order_by(Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        await session.rollback()
        return None
    job.status = "running"
    job.locked_at = now
    job.attempts += 1
    await session.commit()
    return job


def fail(job: Job, error: str, retry: bool = True) -> None:
    """Back to the queue with a growing delay, or failed for good."""
    job.last_error = error[:1000]
    job.locked_at = None
    if retry and job.attempts < MAX_ATTEMPTS:
        job.status = "queued"
        job.run_after = utcnow() + timedelta(minutes=2**job.attempts)
    else:
        job.status = "failed"


async def requeue_stale(session: AsyncSession) -> int:
    """Jobs left running by a worker that died; called when the worker starts."""
    stale = await session.scalars(
        select(Job).where(Job.status == "running", Job.locked_at < utcnow() - STALE_AFTER)
    )
    count = 0
    for job in stale:
        fail(job, "worker stopped while running")
        count += 1
    await session.commit()
    return count


def job_json(job: Job) -> dict:
    return {
        "id": job.id,
        "type": job.type,
        "capture_id": job.capture_id,
        "payload": job.payload,
        "status": job.status,
        "attempts": job.attempts,
        "last_error": job.last_error,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }
