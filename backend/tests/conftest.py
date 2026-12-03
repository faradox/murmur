import base64
import hashlib
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.ids import new_ulid
from config import Settings
from main import create_app

BACKEND_DIR = Path(__file__).resolve().parent.parent


def migrate(database_url: str) -> None:
    """The real migrations, so tests fail when models and migrations drift apart."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = database_url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


@pytest.fixture
def settings(tmp_path) -> Settings:
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'murmur.db'}"
    migrate(db_url)
    return Settings(
        environment="development",
        database_url=db_url,
        data_dir=str(tmp_path / "data"),
        encryption_key_b64=base64.b64encode(os.urandom(32)).decode(),
        encryption_key_id="k1",
        auth_mode="proxy",
        proxy_secret="",
        allowed_user="",
        manage_password="",
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def pair_device(client: TestClient, name: str = "phone") -> dict:
    code = client.post("/api/devices/pairing").json()["code"]
    res = client.post("/api/device/pair", json={"code": code, "name": name})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


@pytest.fixture
def device(client) -> dict:
    return pair_device(client)


def meta(**overrides) -> dict:
    body = {
        "recorded_at": "2026-10-18T09:00:00+00:00",
        "recorded_tz": "Europe/Berlin",
        "duration_ms": 4200,
        "description": None,
        "tags": [],
        "meta_updated_at": "2026-10-18T09:00:05+00:00",
    }
    body.update(overrides)
    return body


def upload(client, headers, capture_id, data: bytes, content_type="audio/ogg", sha=None):
    return client.put(
        f"/api/device/captures/{capture_id}/audio",
        content=data,
        headers={
            **headers,
            "Content-Type": content_type,
            "X-Content-SHA256": sha or hashlib.sha256(data).hexdigest(),
        },
    )


@pytest.fixture
def capture_id() -> str:
    return new_ulid()
