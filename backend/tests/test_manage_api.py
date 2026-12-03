import base64
import os

import pytest

from fastapi.testclient import TestClient

from app.ids import new_ulid
from main import create_app
from tests.conftest import meta, upload


def make_capture(client, device, ms: int, **overrides) -> str:
    capture_id = new_ulid(ms)
    res = client.put(f"/api/device/captures/{capture_id}", json=meta(**overrides), headers=device)
    assert res.status_code == 201
    return capture_id


def test_list_newest_first_with_paging(client, device):
    ids = [make_capture(client, device, 1_760_000_000_000 + i * 1000) for i in range(5)]
    page = client.get("/api/captures?limit=2").json()
    assert [c["id"] for c in page["captures"]] == ids[::-1][:2]
    page2 = client.get(f"/api/captures?limit=2&before={page['next']}").json()
    assert [c["id"] for c in page2["captures"]] == ids[::-1][2:4]
    last = client.get(f"/api/captures?limit=2&before={page2['next']}").json()
    assert [c["id"] for c in last["captures"]] == ids[:1]
    assert last["next"] is None


def test_filters(client, device):
    tagged = make_capture(client, device, 1_760_000_000_000, tags=["todo"])
    described = make_capture(client, device, 1_760_000_001_000, description="hi")
    bare = make_capture(client, device, 1_760_000_002_000)
    assert [c["id"] for c in client.get("/api/captures?tags=TODO").json()["captures"]] == [tagged]
    assert [c["id"] for c in client.get("/api/captures?inbox=true").json()["captures"]] == [bare]
    assert described not in [c["id"] for c in client.get("/api/captures?inbox=true").json()["captures"]]


def test_patch_wins_over_older_phone_metadata(client, device):
    capture_id = make_capture(client, device, 1_760_000_000_000, tags=["a"])
    res = client.patch(f"/api/captures/{capture_id}", json={"description": "from laptop", "tags": ["b"]})
    assert res.status_code == 200
    assert res.json()["tags"] == ["b"]
    # The phone retries its original metadata: must not undo the laptop edit.
    retry = client.put(f"/api/device/captures/{capture_id}", json=meta(tags=["a"], meta_updated_at="2026-10-18T09:00:06+00:00"), headers=device)
    assert retry.json()["applied"] is False
    assert client.get(f"/api/captures/{capture_id}").json()["description"] == "from laptop"


def test_patch_only_given_fields(client, device):
    capture_id = make_capture(client, device, 1_760_000_000_000, tags=["a"], description="keep")
    client.patch(f"/api/captures/{capture_id}", json={"tags": []})
    capture = client.get(f"/api/captures/{capture_id}").json()
    assert capture["tags"] == []
    assert capture["description"] == "keep"


def test_audio_playback_and_ranges(client, device, capture_id):
    data = os.urandom(200_000)
    upload(client, device, capture_id, data)
    full = client.get(f"/api/captures/{capture_id}/audio")
    assert full.status_code == 200
    assert full.content == data
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-type"] == "audio/ogg"

    part = client.get(f"/api/captures/{capture_id}/audio", headers={"Range": "bytes=70000-140000"})
    assert part.status_code == 206
    assert part.content == data[70000:140001]
    assert part.headers["content-range"] == f"bytes 70000-140000/{len(data)}"

    open_end = client.get(f"/api/captures/{capture_id}/audio", headers={"Range": "bytes=199990-"})
    assert open_end.content == data[199990:]
    suffix = client.get(f"/api/captures/{capture_id}/audio", headers={"Range": "bytes=-10"})
    assert suffix.content == data[-10:]
    beyond = client.get(f"/api/captures/{capture_id}/audio", headers={"Range": "bytes=300000-"})
    assert beyond.status_code == 416


def test_audio_missing(client, device):
    capture_id = make_capture(client, device, 1_760_000_000_000)
    assert client.get(f"/api/captures/{capture_id}/audio").status_code == 404
    assert client.get(f"/api/captures/{new_ulid()}").status_code == 404


def test_devices_list(client, device):
    devices = client.get("/api/devices").json()["devices"]
    assert [d["name"] for d in devices] == ["phone"]
    assert devices[0]["revoked_at"] is None


def test_proxy_auth(settings):
    settings.proxy_secret = "s3cret"
    settings.allowed_user = "alice"
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/captures").status_code == 401
        wrong_secret = {"X-Proxy-Secret": "nope", "Remote-User": "alice"}
        assert c.get("/api/captures", headers=wrong_secret).status_code == 401
        wrong_user = {"X-Proxy-Secret": "s3cret", "Remote-User": "mallory"}
        assert c.get("/api/captures", headers=wrong_user).status_code == 403
        ok = {"X-Proxy-Secret": "s3cret", "Remote-User": "alice"}
        assert c.get("/api/captures", headers=ok).status_code == 200
        # Device routes ignore the proxy headers and only accept device tokens.
        assert c.get("/api/device/me", headers=ok).status_code == 401
        assert c.get("/api/health").status_code == 200


def test_production_refuses_without_proxy_settings(settings):
    settings.environment = "production"
    try:
        create_app(settings)
    except RuntimeError as exc:
        assert "PROXY_SECRET" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_tag_modes_and_search(client, device):
    a = make_capture(client, device, 1_760_000_000_000, tags=["todo", "work"], description="Call the bank")
    b = make_capture(client, device, 1_760_000_001_000, tags=["todo"], description="100% sure")
    c = make_capture(client, device, 1_760_000_002_000, tags=["quote"])
    get = lambda q: [x["id"] for x in client.get(f"/api/captures?{q}").json()["captures"]]
    assert get("tags=todo&tags=work") == [a]
    assert get("tags=work&tags=quote&tag_mode=or") == [c, a]
    assert get("q=BANK") == [a]
    assert get("q=100%25") == [b]
    assert get("q=%25") == [b]


def test_calendar_and_day_in_recording_timezone(client, device):
    # 23:30 UTC on Oct 17 is already Oct 18 in Berlin.
    late = make_capture(
        client, device, 1_760_000_000_000,
        recorded_at="2026-10-17T23:30:00+00:00", recorded_tz="Europe/Berlin", duration_ms=1000,
    )
    make_capture(
        client, device, 1_760_000_001_000,
        recorded_at="2026-10-18T10:00:00+00:00", recorded_tz="Europe/Berlin", duration_ms=2000,
    )
    make_capture(
        client, device, 1_760_000_002_000,
        recorded_at="2026-11-01T10:00:00+00:00", recorded_tz="nowhere/Invalid",
    )
    days = client.get("/api/captures/calendar?month=2026-10").json()["days"]
    assert days == {"2026-10-18": {"count": 2, "duration_ms": 3000}}
    assert client.get("/api/captures/calendar?month=2026-11").json()["days"]["2026-11-01"]["count"] == 1
    assert client.get("/api/captures/calendar?month=2026-13").status_code == 422
    day = client.get("/api/captures?day=2026-10-18").json()["captures"]
    assert len(day) == 2 and late in [x["id"] for x in day]
    assert client.get("/api/captures?day=2026-10-17").json()["captures"] == []


def basic(user: str, password: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_basic_auth(settings):
    settings.auth_mode = "basic"
    settings.manage_password = "correct horse battery"
    settings.allowed_user = "alice"
    with TestClient(create_app(settings)) as c:
        res = c.get("/api/captures")
        assert res.status_code == 401
        assert res.headers["www-authenticate"].startswith("Basic ")
        assert c.get("/api/captures", headers=basic("alice", "wrong")).status_code == 401
        assert c.get("/api/captures", headers=basic("mallory", "correct horse battery")).status_code == 401
        assert c.get("/api/captures", headers={"Authorization": "Basic !!!"}).status_code == 401
        # Proxy headers mean nothing in basic mode.
        proxied = {"X-Proxy-Secret": "", "Remote-User": "alice"}
        assert c.get("/api/captures", headers=proxied).status_code == 401
        assert c.get("/api/captures", headers=basic("alice", "correct horse battery")).status_code == 200
        assert c.get("/api/health").status_code == 200


def test_basic_auth_any_user_name_when_unset(settings):
    settings.auth_mode = "basic"
    settings.manage_password = "correct horse battery"
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/captures", headers=basic("whoever", "correct horse battery")).status_code == 200


def test_basic_mode_needs_a_password(settings):
    settings.auth_mode = "basic"
    settings.manage_password = "short"
    with pytest.raises(RuntimeError, match="MANAGE_PASSWORD"):
        create_app(settings)


def test_none_mode_runs_in_production_without_proxy(settings):
    settings.environment = "production"
    settings.auth_mode = "none"
    settings.database_url = "postgresql+asyncpg://u:p@localhost/murmur"
    settings.validate()  # no RuntimeError


def test_authelia_is_an_alias_and_unknown_modes_fail(settings):
    settings.auth_mode = "Authelia"
    settings.validate()
    assert settings.auth_mode == "proxy"
    settings.auth_mode = "ldap"
    with pytest.raises(RuntimeError, match="AUTH_MODE"):
        settings.validate()
