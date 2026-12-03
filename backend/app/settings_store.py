"""Settings changed in the manage UI, stored as rows in ``settings``."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting


def defaults(cfg) -> dict:
    return {
        # Spec 8.4: every new note is transcribed with the local engine.
        "auto_transcribe": True,
        "default_model": cfg.whisper_model,
    }


async def load(session: AsyncSession, cfg) -> dict:
    values = defaults(cfg)
    for row in await session.scalars(select(Setting)):
        if row.key in values:
            values[row.key] = row.value.get("value")
    return values


async def save(session: AsyncSession, changes: dict) -> None:
    """The caller commits."""
    for key, value in changes.items():
        row = await session.get(Setting, key)
        if row is None:
            session.add(Setting(key=key, value={"value": value}))
        else:
            row.value = {"value": value}
