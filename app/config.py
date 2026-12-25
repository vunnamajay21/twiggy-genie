"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: SecretStr = Field(min_length=32)
    token_days: int = 7
    # Where the app is reached from outside. Render sets RENDER_EXTERNAL_URL by itself.
    public_url: str = Field(
        default="http://localhost:8000",
        validation_alias=AliasChoices("PUBLIC_URL", "RENDER_EXTERNAL_URL"),
    )
    # How long the order simulator spends in each status.
    simulator_step_seconds: int = Field(default=30, gt=0)
    # Genie tries these in order and moves on when one is busy. Those without a key are skipped.
    genie_models: str = (
        "gemini/gemini-3.1-flash-lite,gemini/gemini-3.5-flash-lite,groq/openai/gpt-oss-120b"
    )
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        """Hosts hand out postgres:// URLs; SQLAlchemy needs the driver named."""
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
