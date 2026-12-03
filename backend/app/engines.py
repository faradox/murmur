"""Transcription engines as the API sees them (spec 8.1), and the tag policies
that steer them (spec 6.3). The engines' code runs only in the worker
(app/transcription.py); this module stays importable without faster-whisper."""

from dataclasses import dataclass

from app.models import Capture

LOCAL_WHISPER = "local-whisper"


@dataclass(frozen=True)
class EngineInfo:
    name: str
    models: tuple[str, ...]
    # Sends audio away from the server: forbidden for "local only" tags.
    runs_off_server: bool
    label: str


ENGINES: dict[str, EngineInfo] = {
    LOCAL_WHISPER: EngineInfo(
        name=LOCAL_WHISPER,
        models=("tiny", "base", "small"),
        runs_off_server=False,
        label="Whisper on the server",
    ),
}

LANGUAGES = {"de": "German", "en": "English", "ar": "Arabic / Tounsi", "fr": "French"}


@dataclass(frozen=True)
class Policy:
    cloud_allowed: bool
    language: str | None
    engine: str | None


def policy_for(capture: Capture) -> Policy:
    """One "local only" tag wins; language and engine count only when all tags
    that set them agree."""
    tags = capture.tags
    languages = {t.language for t in tags if t.language}
    engines = {t.engine for t in tags if t.engine}
    return Policy(
        cloud_allowed=all(t.cloud_allowed for t in tags),
        language=languages.pop() if len(languages) == 1 else None,
        engine=engines.pop() if len(engines) == 1 else None,
    )


def engine_json(info: EngineInfo, default_model: str) -> dict:
    return {
        "name": info.name,
        "label": info.label,
        "models": list(info.models),
        "default_model": default_model if default_model in info.models else info.models[0],
        "runs_off_server": info.runs_off_server,
    }
