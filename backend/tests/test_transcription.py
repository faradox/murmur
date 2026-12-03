from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import utcnow
from app.engines import LOCAL_WHISPER
from app.jobs import requeue_stale
from app.models import Job, Transcript
from app.transcription import EngineResult, process_next
from tests.conftest import meta, upload


class FakeEngine:
    def __init__(self, text="hello world", language="en", error=None):
        self.text, self.language, self.error = text, language, error
        self.calls = []

    def transcribe(self, audio, model, language, detect_languages):
        self.calls.append({"audio": audio.read(), "model": model, "language": language})
        if self.error:
            raise self.error
        return EngineResult(text=self.text, language=language or self.language, segments=[{"start": 0, "end": 1, "text": self.text}])


async def run(client, engine) -> bool:
    state = client.app.state
    return await process_next(state.sessionmaker, state.audio_store, {LOCAL_WHISPER: engine}, ("de", "en"))


def jobs(client, capture_id) -> list[dict]:
    return client.get(f"/api/jobs?capture={capture_id}").json()["jobs"]


@pytest.mark.anyio
async def test_upload_queues_auto_transcription_and_worker_runs_it(client, device, capture_id):
    upload(client, device, capture_id, b"audio-bytes")
    assert [j["status"] for j in jobs(client, capture_id)] == ["queued"]
    assert jobs(client, capture_id)[0]["payload"]["source"] == "auto"
    assert client.get(f"/api/captures/{capture_id}").json()["transcribing"] is True

    engine = FakeEngine()
    assert await run(client, engine) is True
    assert engine.calls == [{"audio": b"audio-bytes", "model": "small", "language": None}]
    assert await run(client, engine) is False

    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["transcribing"] is False
    assert capture["transcript"]["text"] == "hello world"
    transcripts = client.get(f"/api/captures/{capture_id}/transcripts").json()["transcripts"]
    assert len(transcripts) == 1 and transcripts[0]["preferred"] is True
    assert transcripts[0]["detected_language"] == "en"
    assert [c["id"] for c in client.get("/api/captures?q=WORLD").json()["captures"]] == [capture_id]


def test_auto_transcribe_can_be_switched_off(client, device, capture_id):
    assert client.patch("/api/settings", json={"auto_transcribe": False}).json()["auto_transcribe"] is False
    upload(client, device, capture_id, b"x")
    assert jobs(client, capture_id) == []
    assert client.patch("/api/settings", json={"default_model": "huge"}).status_code == 422


@pytest.mark.anyio
async def test_tounsi_tag_sets_arabic_and_low_confidence(client, device, capture_id):
    client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["tounsi"]), headers=device)
    upload(client, device, capture_id, b"x")
    engine = FakeEngine(text="مرحبا")
    await run(client, engine)
    assert engine.calls[0]["language"] == "ar"
    transcript = client.get(f"/api/captures/{capture_id}").json()["transcript"]
    assert transcript["low_confidence"] is True and transcript["language"] == "ar"


@pytest.mark.anyio
async def test_manual_transcribe_dedupes_and_validates(client, device, capture_id):
    client.patch("/api/settings", json={"auto_transcribe": False})
    client.put(f"/api/device/captures/{capture_id}", json=meta(), headers=device)
    url = f"/api/captures/{capture_id}/transcripts"
    assert client.post(url, json={}).status_code == 409
    upload(client, device, capture_id, b"x")
    first = client.post(url, json={"model": "base", "language": "de"})
    assert first.status_code == 202
    assert client.post(url, json={"model": "base", "language": "de"}).json()["id"] == first.json()["id"]
    assert client.post(url, json={"model": "nope"}).status_code == 422
    assert client.post(url, json={"language": "xx"}).status_code == 422
    assert client.post(url, json={"engine": "cloud"}).status_code == 422
    engine = FakeEngine()
    await run(client, engine)
    assert engine.calls[0]["model"] == "base" and engine.calls[0]["language"] == "de"


@pytest.mark.anyio
async def test_preferred_edit_delete(client, device, capture_id):
    upload(client, device, capture_id, b"x")
    await run(client, FakeEngine(text="first"))
    client.post(f"/api/captures/{capture_id}/transcripts", json={"model": "base"})
    await run(client, FakeEngine(text="second"))
    first, second = sorted(
        client.get(f"/api/captures/{capture_id}/transcripts").json()["transcripts"], key=lambda t: t["created_at"]
    )
    assert first["preferred"] and not second["preferred"]

    client.patch(f"/api/transcripts/{second['id']}", json={"preferred": True, "edited_text": "second, fixed"})
    summary = client.get(f"/api/captures/{capture_id}").json()["transcript"]
    assert summary["id"] == second["id"] and summary["text"] == "second, fixed"
    assert [c["id"] for c in client.get("/api/captures?q=fixed").json()["captures"]] == [capture_id]
    assert client.get("/api/captures?q=first").json()["captures"] == []

    client.delete(f"/api/transcripts/{second['id']}")
    remaining = client.get(f"/api/captures/{capture_id}/transcripts").json()["transcripts"]
    assert [t["id"] for t in remaining] == [first["id"]] and remaining[0]["preferred"]


@pytest.mark.anyio
async def test_engine_errors_retry_then_fail(client, device, capture_id):
    upload(client, device, capture_id, b"x")
    engine = FakeEngine(error=RuntimeError("model exploded"))
    await run(client, engine)
    job = jobs(client, capture_id)[0]
    assert job["status"] == "queued" and "model exploded" in job["last_error"]
    # Not due yet: the retry waits.
    assert await run(client, engine) is False
    state = client.app.state
    for _ in range(2):
        async with state.sessionmaker() as session:
            row = await session.get(Job, job["id"])
            row.run_after = utcnow() - timedelta(seconds=1)
            await session.commit()
        await run(client, engine)
    assert jobs(client, capture_id)[0]["status"] == "failed"


@pytest.mark.anyio
async def test_purge_removes_transcripts(client, device, capture_id):
    upload(client, device, capture_id, b"x")
    await run(client, FakeEngine())
    client.delete(f"/api/captures/{capture_id}")
    client.delete(f"/api/captures/{capture_id}?permanent=true")
    state = client.app.state
    async with state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(Transcript)) == 0


@pytest.mark.anyio
async def test_requeue_stale(client, device, capture_id):
    upload(client, device, capture_id, b"x")
    state = client.app.state
    async with state.sessionmaker() as session:
        row = (await session.execute(select(Job))).scalar_one()
        row.status = "running"
        row.locked_at = utcnow() - timedelta(hours=2)
        row.attempts = 1
        await session.commit()
        assert await requeue_stale(session) == 1
    assert jobs(client, capture_id)[0]["status"] == "queued"


@pytest.mark.anyio
async def test_transcribe_missing_backfills_once(client, device, capture_id):
    client.patch("/api/settings", json={"auto_transcribe": False})
    upload(client, device, capture_id, b"x")
    assert client.post("/api/transcribe-missing").json() == {"queued": 1}
    # Already queued: not again.
    assert client.post("/api/transcribe-missing").json() == {"queued": 0}
    await run(client, FakeEngine())
    assert client.post("/api/transcribe-missing").json() == {"queued": 0}
