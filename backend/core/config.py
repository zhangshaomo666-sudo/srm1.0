"""Read deployment settings from the independent backend's .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SRM_", env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8", extra="ignore",
    )

    host: str = "127.0.0.1"
    # Required configuration: there is deliberately no Python port fallback.
    port: int = Field(gt=0, le=65535)
    database_url: str = "sqlite:///./data/srm.db"
    demo_auth_enabled: bool = True

    @field_validator("database_url")
    @classmethod
    def independent_sqlite(cls, value: str) -> str:
        if not value.startswith("sqlite:///"):
            raise ValueError("本阶段仅支持独立 SQLite 数据库")
        relative = value.removeprefix("sqlite:///")
        if relative != ":memory:" and not Path(relative).is_absolute():
            return "sqlite:///" + (BACKEND_DIR / relative).resolve().as_posix()
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
