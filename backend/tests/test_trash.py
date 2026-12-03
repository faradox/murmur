import os
from datetime import timedelta

import pytest

from app.db import utcnow
from app.models import Capture
from app.trash import TRASH_DAYS, purge_expired
from tests.conftest import meta, upload
from tests.test_manage_api import make_capture


def ids(res) -> list[str]:
    return [c["id"] for c in res.json()["captures"]]


def test_delete_restore(client, device):
    capture_id = make_capture(client, device, 1_760_000_000_000)
    assert client.delete(f"/api/captures/{capture_id}").status_code == 200
    assert ids(client.get("/api/captures")) == []
    assert ids(client.get("/api/captures?trash=true")) == [capture_id]
    assert client.get(f"/api/captures/{capture_id}").status_code == 404
    assert client.patch(f"/api/captures/{capture_id}", json={"tags": ["x"]}).status_code == 404

    assert client.post(f"/api/captures/{capture_id}/restore").status_code == 200
    assert ids(client.get("/api/captures")) == [capture_id]
    assert ids(client.get("/api/captures?trash=true")) == []
    assert client.post(f"/api/captures/{capture_id}/restore").status_code == 404


def test_permanent_delete_only_from_trash(client, device, capture_id, settings):
    upload(client, device, capture_id, os.urandom(1000))
    url = f"/api/captures/{capture_id}"
    assert client.delete(f"{url}?permanent=true").status_code == 404
    client.delete(url)
    files = [f for _, _, fs in os.walk(os.path.join(settings.data_dir, "audio")) for f in fs]
    assert len(files) == 1
    assert client.delete(f"{url}?permanent=true").json()["status"] == "purged"
    files = [f for _, _, fs in os.walk(os.path.join(settings.data_dir, "audio")) for f in fs]
    assert files == []
    assert ids(client.get("/api/captures?trash=true")) == []
    assert client.get(f"{url}/audio").status_code == 404


def test_purged_capture_stays_gone_for_the_phone(client, device, capture_id):
    upload(client, device, capture_id, b"abc")
    client.delete(f"/api/captures/{capture_id}")
    client.delete(f"/api/captures/{capture_id}?permanent=true")
    later = meta(description="late edit", meta_updated_at="2030-01-01T00:00:00+00:00")
    res = client.put(f"/api/device/captures/{capture_id}", json=later, headers=device)
    assert res.status_code == 200 and res.json()["applied"] is False
    assert upload(client, device, capture_id, b"abc").status_code == 200
    assert ids(client.get("/api/captures")) == []


@pytest.mark.anyio
async def test_purge_expired(client, device):
    old = make_capture(client, device, 1_760_000_000_000)
    recent = make_capture(client, device, 1_760_000_001_000)
    client.delete(f"/api/captures/{old}")
    client.delete(f"/api/captures/{recent}")
    state = client.app.state
    async with state.sessionmaker() as session:
        capture = await session.get(Capture, old)
        capture.deleted_at = utcnow() - timedelta(days=TRASH_DAYS + 1)
        await session.commit()
    assert await purge_expired(state.sessionmaker, state.audio_store) == 1
    assert ids(client.get("/api/captures?trash=true")) == [recent]
