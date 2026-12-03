import base64
import binascii
import logging
import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


AUTH_MODES = ("proxy", "basic", "none")
MIN_MANAGE_PASSWORD = 12


def _normalize_auth_mode(mode: str) -> str:
    mode = (mode or "proxy").strip().lower()
    return "proxy" if mode == "authelia" else mode


def _async_url(url: str) -> str:
    """postgresql://... -> postgresql+asyncpg://..., sqlite://... -> sqlite+aiosqlite://..."""
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    if url.startswith("sqlite://"):
        return "sqlite+aiosqlite://" + url[len("sqlite://") :]
    return url


@dataclass
class Settings:
    environment: str = field(default_factory=lambda: _env("ENVIRONMENT", "development"))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))
    port: int = field(default_factory=lambda: int(_env("PORT", "8000")))
    database_url: str = field(
        default_factory=lambda: _async_url(
            _env("DATABASE_URL", "sqlite:///data/murmur.db")
        )
    )
    # Encrypted audio files (mounted volume).
    data_dir: str = field(default_factory=lambda: _env("DATA_DIR", "data"))
    # Base64 of 32 random bytes. Files record the key id, so keys can rotate.
    encryption_key_b64: str = field(default_factory=lambda: _env("ENCRYPTION_KEY"))
    encryption_key_id: str = field(default_factory=lambda: _env("ENCRYPTION_KEY_ID", "k1"))
    # How the manage API (web UI) authenticates, app/auth.current_user:
    # "proxy" (alias "authelia"): a reverse proxy logs in (Authelia, or nginx
    #   basic auth, ...) and passes Remote-User plus the proxy secret.
    # "basic": the backend itself asks for HTTP Basic auth (MANAGE_PASSWORD).
    # "none": no login at all; only for a backend nobody else can reach.
    # The phone API always uses device tokens, whatever the mode.
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "proxy"))
    # proxy: shared with nginx, proves a request came through it (spec 4.3).
    proxy_secret: str = field(default_factory=lambda: _env("PROXY_SECRET"))
    # proxy: the one Remote-User allowed in. basic: the user name (empty = any).
    allowed_user: str = field(default_factory=lambda: _env("ALLOWED_USER"))
    # basic: the password.
    manage_password: str = field(default_factory=lambda: _env("MANAGE_PASSWORD"))

    # Transcription (spec 8). The worker downloads models once into models_dir.
    whisper_model: str = field(default_factory=lambda: _env("WHISPER_MODEL", "small"))
    whisper_threads: int = field(default_factory=lambda: int(_env("WHISPER_THREADS", "2")))
    models_dir: str = field(default_factory=lambda: _env("MODELS_DIR", "models"))
    detect_languages: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            lang.strip() for lang in _env("DETECT_LANGUAGES", "de,en").split(",") if lang.strip()
        )
    )

    device_token_idle_days: int = 90
    pairing_code_ttl_seconds: int = 300
    # Matches the recorder's file cap on the phone and nginx client_max_body_size.
    max_upload_bytes: int = 100 * 1024 * 1024
    pair_limit: tuple[int, float] = (10, 600.0)

    def __post_init__(self) -> None:
        self.auth_mode = _normalize_auth_mode(self.auth_mode)

    @property
    def debug(self) -> bool:
        return self.environment == "development"

    @property
    def encryption_key(self) -> bytes:
        try:
            key = base64.b64decode(self.encryption_key_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RuntimeError("ENCRYPTION_KEY is not valid base64") from exc
        if len(key) != 32:
            raise RuntimeError("ENCRYPTION_KEY must decode to 32 bytes")
        return key

    def validate(self) -> None:
        """Fail at startup instead of serving with a half-configured security setup."""
        self.encryption_key  # noqa: B018 - raises if missing or malformed
        self.auth_mode = _normalize_auth_mode(self.auth_mode)
        if self.auth_mode not in AUTH_MODES:
            raise RuntimeError(
                f"AUTH_MODE must be one of {', '.join(AUTH_MODES)} (or authelia), got {self.auth_mode!r}"
            )
        if self.auth_mode == "proxy" and not self.debug and not (self.proxy_secret and self.allowed_user):
            raise RuntimeError("AUTH_MODE=proxy: PROXY_SECRET and ALLOWED_USER are required in production")
        if self.auth_mode == "basic" and len(self.manage_password) < MIN_MANAGE_PASSWORD:
            raise RuntimeError(
                f"AUTH_MODE=basic: MANAGE_PASSWORD must have at least {MIN_MANAGE_PASSWORD} characters"
            )
        if self.auth_mode == "none" and not self.debug:
            logging.getLogger(__name__).warning(
                "AUTH_MODE=none: the manage API has no login; anyone who reaches it can read every note"
            )
        if not self.debug and not self.database_url.startswith("postgresql"):
            raise RuntimeError("DATABASE_URL must point at Postgres in production")


settings = Settings()
