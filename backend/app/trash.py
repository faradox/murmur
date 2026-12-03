"""Trash (spec section 5): deleted captures stay 30 days, then their audio and
labels are purged. The row stays as a tombstone (status ``purged``), so a phone
retrying an old upload cannot bring the capture back."""

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.captures import emit
from app.db import utcnow
from app.models import Capture, Job, Transcript
from app.storage import AudioStore

log = logging.getLogger(__name__)

TRASH_DAYS = 30
PURGE_INTERVAL_SECONDS = 6 * 3600


async def purge_capture(session: AsyncSession, store: AudioStore, capture: Capture) -> None:
    """Delete the audio files and labels; the caller commits."""
    for asset in list(capture.assets):
        store.remove(asset.storage_key)
        await session.delete(asset)
    capture.assets = []
    capture.tags = []
    await session.execute(delete(Transcript).where(Transcript.capture_id == capture.id))
    await session.execute(
        delete(Job).where(Job.capture_id == capture.id, Job.status.in_(("queued", "failed")))
    )
    capture.description = None
    capture.status = "purged"
    if capture.deleted_at is None:
        capture.deleted_at = utcnow()
    emit(session, "capture.purged", capture.id)


async def purge_expired(sessionmaker: async_sessionmaker, store: AudioStore) -> int:
    cutoff = utcnow() - timedelta(days=TRASH_DAYS)
    async with sessionmaker() as session:
        expired = await session.scalars(
            select(Capture).where(
                Capture.deleted_at < cutoff, Capture.status != "purged"
            )
        )
        count = 0
        for capture in expired:
            await purge_capture(session, store, capture)
            count += 1
        await session.commit()
    return count


async def purge_loop(sessionmaker: async_sessionmaker, store: AudioStore) -> None:
    while True:
        try:
            count = await purge_expired(sessionmaker, store)
            if count:
                log.info("Purged %d captures from the trash", count)
        except Exception:
            log.exception("Trash purge failed")
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)
