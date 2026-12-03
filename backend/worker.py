"""murmur-worker: runs queued jobs (transcription) one at a time (spec 8.2)."""

import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from app.db import make_sessionmaker
from app.engines import LOCAL_WHISPER
from app.jobs import requeue_stale
from app.storage import AudioStore
from app.transcription import process_next
from config import settings

IDLE_SECONDS = 5
UNLOAD_AFTER_SECONDS = 120

log = logging.getLogger("murmur.worker")


async def wait_for_database(sessionmaker) -> int:
    """The backend runs the migrations when it starts; on a deploy the worker can
    come up first, before the jobs table exists. Returns the requeued job count."""
    while True:
        try:
            async with sessionmaker() as session:
                return await requeue_stale(session)
        except SQLAlchemyError as exc:
            log.info("Waiting for the database and its migrations (%s)", type(exc).__name__)
            await asyncio.sleep(IDLE_SECONDS)


async def main() -> None:
    settings.validate()
    from app.whisper_engine import LocalWhisper  # heavy import, worker only

    sessionmaker = make_sessionmaker(settings.database_url)
    store = AudioStore(
        settings.data_dir,
        settings.encryption_key_id,
        {settings.encryption_key_id: settings.encryption_key},
    )
    engines = {LOCAL_WHISPER: LocalWhisper(settings.models_dir, settings.whisper_threads)}
    stale = await wait_for_database(sessionmaker)
    log.info("Worker started (%d stale jobs requeued)", stale)
    idle = 0.0
    while True:
        try:
            busy = await process_next(sessionmaker, store, engines, settings.detect_languages)
        except Exception:
            log.exception("Worker loop error")
            busy = False
        if busy:
            idle = 0.0
            continue
        await asyncio.sleep(IDLE_SECONDS)
        idle += IDLE_SECONDS
        if idle >= UNLOAD_AFTER_SECONDS:
            # The server has little memory: give the model back between bursts.
            for engine in engines.values():
                engine.unload()


if __name__ == "__main__":
    logging.basicConfig(level=settings.log_level)
    asyncio.run(main())
