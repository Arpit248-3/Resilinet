import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    model_config = SettingsConfigDict(env_prefix="RESILINET_", frozen=True)
    db_path: Path = Field(default_factory=default_database)
    busy_ms: int = Field(500, ge=10, le=5000)
    request_seconds: float = Field(8, ge=0.1, le=60)
    body_bytes: int = Field(32768, ge=1024, le=262144)
    lease_seconds: int = Field(60, ge=1, le=3600)
    max_attempts: int = Field(5, ge=1, le=20)
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")

    @field_validator("db_path")
    @classmethod
    def validate_path(cls, path: Path) -> Path:
        return local_path(path)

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
