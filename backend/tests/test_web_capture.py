import hashlib

from app.ids import new_ulid
from tests.conftest import meta, upload


def put_web(client, capture_id, data: bytes, content_type="audio/webm;codecs=opus"):
    return client.put(
        f"/api/captures/{capture_id}/audio",
        content=data,
        headers={"Content-Type": content_type, "X-Content-SHA256": hashlib.sha256(data).hexdigest()},
    )


def test_browser_capture_roundtrip(client):
    capture_id = new_ulid()
    res = client.put(f"/api/captures/{capture_id}", json=meta(description="from the laptop", tags=["work"]))
    assert res.status_code == 201
    assert put_web(client, capture_id, b"webm-bytes").status_code == 201
    assert put_web(client, capture_id, b"webm-bytes").status_code == 200
    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["device_id"] is None
    assert capture["status"] == "ready"
    assert capture["audio"]["mime"] == "audio/webm"
    assert capture["tags"] == ["work"]
    assert client.get(f"/api/captures/{capture_id}/audio").content == b"webm-bytes"


def test_browser_cannot_overwrite_phone_captures(client, device, capture_id):
    upload(client, device, capture_id, b"phone")
    assert client.put(f"/api/captures/{capture_id}", json=meta()).status_code == 403
    assert put_web(client, capture_id, b"other").status_code == 403
    web_id = new_ulid()
    put_web(client, web_id, b"web")
    assert client.put(f"/api/device/captures/{web_id}", json=meta(), headers=device).status_code == 403
