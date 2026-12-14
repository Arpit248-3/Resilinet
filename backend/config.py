import os
import secrets
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEMO_USER = "cd5601cb-79ba-4cc4-91c0-7dcaeeee0002"


def default_database() -> Path:
    base = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "ResiliNet" / "development.sqlite3"


def local_path(path: Path) -> Path:
    if not path.is_absolute() or str(path).startswith(("//", "\\\\")):
        raise ValueError("Choose an absolute local file path")
    path = path.resolve()
    if any(p.casefold().startswith("onedrive") for p in path.parts):
        raise ValueError("Use storage outside synced folders")
    if os.name == "nt":
        import ctypes

        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise ValueError("Network drives do not support local WAL")
    return path


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RESILINET_", frozen=True, hide_input_in_errors=True
    )
    environment: Literal["development", "production"] = "development"
    jwt_key: SecretStr | None = None
    access_seconds: int = Field(900, ge=60, le=1800)
    global_limit: int = Field(1800, ge=1, le=50000)
    operation_limit: int = Field(600, ge=1, le=10000)
    sync_concurrency: int = Field(4, ge=1, le=16)
    worker_concurrency: int = Field(4, ge=1, le=32)
    guest_limit: int = Field(15, ge=1, le=1000)
    account_limit: int = Field(180, ge=1, le=2000)
    login_limit: int = Field(8, ge=1, le=100)
    db_path: Path = Field(default_factory=default_database)
    signing_key_dir: Path | None = None
    signing_active_key_id: UUID | None = None
    busy_ms: int = Field(500, ge=10, le=5000)
    request_seconds: float = Field(8, ge=0.1, le=60)
    exercise_seconds: float = Field(25, ge=1, le=60)
    body_bytes: int = Field(32768, ge=1024, le=262144)
    lease_seconds: int = Field(60, ge=1, le=3600)
    max_attempts: int = Field(5, ge=1, le=20)
    engine_timeout_seconds: float = Field(10.0, ge=0.05, le=120.0)
    engine_concurrency: int = Field(4, ge=1, le=32)
    suspicious_people_threshold: int = Field(10000, ge=1, le=10000000)
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")

    @model_validator(mode="after")
    def signing_config(self):
        if self.environment == "production":
            if (
                not self.jwt_key
                or not self.cors_origins
                or any(not x.startswith("https://") for x in self.cors_origins)
            ):
                raise ValueError("Production requires a signing key and explicit HTTPS origins")
        if self.jwt_key is None:
            object.__setattr__(self, "jwt_key", SecretStr(secrets.token_hex(32)))
        key = self.jwt_key.get_secret_value()
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key) or len(set(key)) < 8:
            raise ValueError("Use a random 32-byte key encoded as lowercase hex")
        return self

    @field_validator("db_path")
    @classmethod
    def validate_path(cls, path: Path) -> Path:
        return local_path(path)

    @field_validator("signing_key_dir")
    @classmethod
    def validate_signing_key_dir(cls, path: Path | None) -> Path | None:
        return local_path(path) if path is not None else None

    @field_validator("cors_origins")
    @classmethod
    def check_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or "*" in origin
                or parsed.username is not None
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("Use explicit HTTP(S) origins without paths")
        return origins
