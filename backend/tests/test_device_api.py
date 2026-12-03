import asyncio
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.db import utcnow
from app.ids import new_ulid, ulid_time
from app.models import Device, Event
from tests.conftest import meta, pair_device, upload


# The app's engine lives on the TestClient's event loop; tests use their own.
def _db(client, work):
    async def go():
        engine = create_async_engine(client.app.state.settings.database_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                return await work(conn)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def events(client) -> list[tuple[str, str | None, dict]]:
    async def load(conn):
        rows = await conn.execute(select(Event.type, Event.capture_id, Event.data).order_by(Event.id))
        return [tuple(r) for r in rows]

    return _db(client, load)


def run_sql(client, statement) -> None:
    async def go(conn):
        await conn.execute(statement)

    _db(client, go)


# --- Pairing ---


def test_pairing_accepts_sloppy_typing_once(client):
    code = client.post("/api/devices/pairing").json()["code"]
    sloppy = code.lower().replace("-", " ").replace("1", "l").replace("0", "o")
    res = client.post("/api/device/pair", json={"code": sloppy, "name": "OnePlus 9"})
    assert res.status_code == 200
    token = res.json()["token"]
    me = client.get("/api/device/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["name"] == "OnePlus 9"
    assert me.json()["scopes"] == ["capture:write"]

    again = client.post("/api/device/pair", json={"code": code, "name": "thief"})
    assert again.status_code == 400


def test_expired_code_is_rejected(client):
    code = client.post("/api/devices/pairing").json()["code"]
    from app.models import PairingCode

    run_sql(client, update(PairingCode).values(expires_at=utcnow() - timedelta(seconds=1)))
    assert client.post("/api/device/pair", json={"code": code, "name": "x"}).status_code == 400


def test_bad_or_missing_token(client, device):
    assert client.get("/api/device/me").status_code == 401
    assert client.get("/api/device/me", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_revoked_device_is_locked_out(client, device):
    device_id = client.get("/api/device/me", headers=device).json()["device_id"]
    assert client.delete(f"/api/devices/{device_id}").status_code == 200
    assert client.get("/api/device/me", headers=device).status_code == 401


def test_idle_expiry(client, device):
    run_sql(client, update(Device).values(last_used_at=utcnow() - timedelta(days=91)))
    assert client.get("/api/device/me", headers=device).status_code == 401


def test_recent_use_keeps_device_alive(client, device):
    run_sql(client, update(Device).values(last_used_at=utcnow() - timedelta(days=89)))
    assert client.get("/api/device/me", headers=device).status_code == 200
    run_sql(client, update(Device).values(last_used_at=utcnow() - timedelta(days=89)))
    assert client.get("/api/device/me", headers=device).status_code == 200


# --- Metadata ---


def test_metadata_then_audio(client, device, capture_id):
    res = client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["TODO", "mindful", "todo"]), headers=device)
    assert res.status_code == 201
    assert res.json()["status"] == "awaiting_audio"

    data = b"OggS" + b"\x00" * 5000
    res = upload(client, device, capture_id, data)
    assert res.status_code == 201
    assert res.json()["status"] == "ready"

    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["tags"] == ["mindful", "todo"]
    assert capture["duration_ms"] == 4200
    assert capture["recorded_tz"] == "Europe/Berlin"
    assert capture["audio"] == {"mime": "audio/ogg", "size_bytes": len(data)}

    types = [t for t, _, _ in events(client)]
    assert types == ["capture.created", "capture.tagged", "capture.tagged", "capture.audio_ready"]


def test_audio_first_then_metadata(client, device, capture_id):
    assert upload(client, device, capture_id, b"abc").status_code == 201
    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["recorded_at"] == ulid_time(capture_id).isoformat()
    assert capture["status"] == "ready"

    res = client.put(f"/api/device/captures/{capture_id}", json=meta(description="  a quote  "), headers=device)
    assert res.status_code == 200
    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["description"] == "a quote"
    assert capture["status"] == "ready"


def test_older_metadata_is_ignored(client, device, capture_id):
    client.put(f"/api/device/captures/{capture_id}", json=meta(description="new", meta_updated_at="2026-10-18T10:00:00+00:00"), headers=device)
    res = client.put(f"/api/device/captures/{capture_id}", json=meta(description="old", meta_updated_at="2026-10-18T09:30:00+00:00"), headers=device)
    assert res.json()["applied"] is False
    assert client.get(f"/api/captures/{capture_id}").json()["description"] == "new"


def test_retried_metadata_is_harmless(client, device, capture_id):
    body = meta(tags=["quote"])
    assert client.put(f"/api/device/captures/{capture_id}", json=body, headers=device).status_code == 201
    assert client.put(f"/api/device/captures/{capture_id}", json=body, headers=device).json()["applied"] is False
    assert [t for t, _, _ in events(client)] == ["capture.created", "capture.tagged"]


def test_untag_and_retag_events(client, device, capture_id):
    client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["a", "b"]), headers=device)
    client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["b", "c"], meta_updated_at="2026-10-18T09:01:00+00:00"), headers=device)
    tag_events = [(t, d["tag"]) for t, _, d in events(client) if t.startswith("capture.") and "tag" in d]
    assert tag_events == [
        ("capture.tagged", "a"),
        ("capture.tagged", "b"),
        ("capture.tagged", "c"),
        ("capture.untagged", "a"),
    ]


def test_invalid_input(client, device, capture_id):
    assert client.put("/api/device/captures/not-a-ulid", json=meta(), headers=device).status_code == 422
    assert client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["no spaces"]), headers=device).status_code == 422
    naive = meta(recorded_at="2026-10-18T09:00:00")
    assert client.put(f"/api/device/captures/{capture_id}", json=naive, headers=device).status_code == 422


def test_other_device_cannot_touch_capture(client, device, capture_id):
    client.put(f"/api/device/captures/{capture_id}", json=meta(), headers=device)
    other = pair_device(client, "tablet")
    later = meta(meta_updated_at="2026-10-18T11:00:00+00:00")
    assert client.put(f"/api/device/captures/{capture_id}", json=later, headers=other).status_code == 403
    assert upload(client, other, capture_id, b"x").status_code == 403


def test_device_tag_list(client, device):
    names = [t["name"] for t in client.get("/api/device/tags", headers=device).json()["tags"]]
    assert names == ["private", "tounsi"]


# --- Audio ---


def test_audio_retry_same_and_different(client, device, capture_id, settings):
    data = b"voice" * 1000
    assert upload(client, device, capture_id, data).status_code == 201
    assert upload(client, device, capture_id, data).status_code == 200
    assert upload(client, device, capture_id, b"other").status_code == 409
    stored = list(Path(settings.data_dir, "audio").rglob("*.enc"))
    assert len(stored) == 1
    assert data not in stored[0].read_bytes()  # encrypted at rest
    assert [t for t, _, _ in events(client)].count("capture.audio_ready") == 1


def test_audio_checksum_mismatch(client, device, capture_id, settings):
    res = upload(client, device, capture_id, b"abc", sha="0" * 64)
    assert res.status_code == 400
    assert client.get(f"/api/captures/{capture_id}").status_code == 404
    assert list(Path(settings.data_dir, "audio", "tmp").iterdir()) == []


def test_audio_validation(client, device, capture_id):
    assert upload(client, device, capture_id, b"x", content_type="text/plain").status_code == 415
    res = client.put(
        f"/api/device/captures/{capture_id}/audio",
        content=b"x",
        headers={**device, "Content-Type": "audio/ogg"},
    )
    assert res.status_code == 400


def test_audio_too_large(client, device, capture_id, settings):
    settings.max_upload_bytes = 1000
    assert upload(client, device, capture_id, b"x" * 1001).status_code == 413
    assert list(Path(settings.data_dir, "audio", "tmp").iterdir()) == []
    assert upload(client, device, capture_id, b"x" * 1000).status_code == 201


def test_webm_from_browser_keeps_codec_param(client, device):
    capture_id = new_ulid()
    res = upload(client, device, capture_id, b"webm", content_type="audio/webm;codecs=opus")
    assert res.status_code == 201
    assert client.get(f"/api/captures/{capture_id}").json()["audio"]["mime"] == "audio/webm"


def test_payloads_shaped_like_the_android_syncer(client, device):
    """Instant.toString() timestamps, missing description, null duration (interrupted)."""
    capture_id = new_ulid()
    body = {
        "recorded_at": "2026-10-18T09:00:00.123Z",
        "recorded_tz": "Europe/Berlin",
        "duration_ms": None,
        "tags": [],
        "meta_updated_at": "2026-10-18T09:00:04.5Z",
    }
    res = client.put(f"/api/device/captures/{capture_id}", json=body, headers=device)
    assert res.status_code == 201, res.text
    labeled = {**body, "description": "later", "tags": ["quote"], "meta_updated_at": "2026-10-18T09:05:00.001Z"}
    assert client.put(f"/api/device/captures/{capture_id}", json=labeled, headers=device).json()["applied"] is True
    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["recorded_at"].startswith("2026-10-18T09:00:00.123")
    assert capture["duration_ms"] is None
    assert capture["tags"] == ["quote"]


def test_device_discard_moves_to_trash(client, device, capture_id):
    upload(client, device, capture_id, b"abc")
    res = client.delete(f"/api/device/captures/{capture_id}", headers=device)
    assert res.json()["status"] == "trashed"
    assert client.delete(f"/api/device/captures/{capture_id}", headers=device).status_code == 200
    trash = client.get("/api/captures?trash=true").json()["captures"]
    assert [c["id"] for c in trash] == [capture_id]
    assert client.delete(f"/api/device/captures/{new_ulid()}", headers=device).json()["status"] == "absent"
    other = pair_device(client, "tablet")
    assert client.delete(f"/api/device/captures/{capture_id}", headers=other).status_code == 403
