import asyncio
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from app.api import device, devices, health, manage, tags, transcripts, web_capture
from app.db import make_sessionmaker
from app.ratelimit import RateLimiter
from app.storage import AudioStore
from app.trash import purge_loop
from config import Settings, settings


def create_app(cfg: Settings = settings) -> FastAPI:
    cfg.validate()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = cfg
        app.state.sessionmaker = make_sessionmaker(cfg.database_url)
        app.state.audio_store = AudioStore(
            cfg.data_dir, cfg.encryption_key_id, {cfg.encryption_key_id: cfg.encryption_key}
        )
        app.state.pair_limiter = RateLimiter(*cfg.pair_limit)
        purger = asyncio.create_task(purge_loop(app.state.sessionmaker, app.state.audio_store))
        try:
            yield
        finally:
            purger.cancel()
            await app.state.sessionmaker.kw["bind"].dispose()

    app = FastAPI(
        title="murmur",
        docs_url="/api/docs" if cfg.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if cfg.debug else None,
        lifespan=lifespan,
    )
    # Device routes first: /api/device/* must never fall through to the manage router.
    app.include_router(health.router, prefix="/api")
    app.include_router(device.router, prefix="/api")
    app.include_router(manage.router, prefix="/api")
    app.include_router(tags.router, prefix="/api")
    app.include_router(devices.router, prefix="/api")
    app.include_router(web_capture.router, prefix="/api")
    app.include_router(transcripts.router, prefix="/api")
    return app


logging.basicConfig(level=settings.log_level)

if __name__ == "__main__":
    uvicorn.run(
        "main:create_app",
        factory=True,
        host="0.0.0.0",
        port=settings.port,
        reload=settings.debug,
        reload_excludes=["data"],
        # Paths and headers of private notes have no business in logs.
        access_log=settings.debug,
    )
