"""Read deployment settings from the independent backend's .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SRM_", env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True, validate_by_name=True,
    )

    host: str = "127.0.0.1"
    # Required configuration: there is deliberately no Python port fallback.
    port: int = Field(gt=0, le=65535)
    database_url: str = "sqlite:///./data/srm.db"
    uploads_dir: Path = BACKEND_DIR / "data" / "uploads"
    demo_auth_enabled: bool = True
    ai_role_switch_strict: bool = Field(True, validation_alias=AliasChoices("AI_ROLE_SWITCH_STRICT", "SRM_AI_ROLE_SWITCH_STRICT"))
    demo_switch_pin: SecretStr = Field(SecretStr(""), validation_alias=AliasChoices("DEMO_SWITCH_PIN", "SRM_DEMO_SWITCH_PIN"))
    demo_switch_ttl_minutes: int = Field(15, ge=1, le=60, validation_alias=AliasChoices("DEMO_SWITCH_TTL_MINUTES", "SRM_DEMO_SWITCH_TTL_MINUTES"))
    ai_default_user_id: str = Field("EMP008", min_length=1, max_length=20,
                                   validation_alias=AliasChoices("AI_DEFAULT_USER_ID", "SRM_AI_DEFAULT_USER_ID"))

    @field_validator("ai_default_user_id")
    @classmethod
    def default_is_employee_code(cls, value: str) -> str:
        if not value.isascii() or not value.isalnum() or value.isdigit():
            raise ValueError("AI_DEFAULT_USER_ID 必须为员工工号")
        return value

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
