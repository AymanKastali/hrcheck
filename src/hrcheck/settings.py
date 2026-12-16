"""Service addresses and the answer model, read and validated from environment variables.

Each entry point (api, worker, migrate) calls `Settings.settings_cached()` first, so a missing
or malformed variable stops it at startup instead of on the first request.
"""

from pydantic import Field, HttpUrl, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Defaults are the Compose service names; values Compose also reads are required.

    An empty variable counts as unset: optional ones fall back to their default.
    """

    model_config = SettingsConfigDict(frozen=True, env_ignore_empty=True)

    postgres_host: str = "postgres"
    postgres_user: str = Field(min_length=1)
    postgres_db: str = Field(min_length=1)
    postgres_password: SecretStr = Field(min_length=1)

    redis_url: RedisDsn = RedisDsn("redis://redis:6379/0")

    ollama_url: HttpUrl = HttpUrl("http://ollama:11434")
    answer_model: str = Field(min_length=1)

    embed_url: HttpUrl = HttpUrl("http://embed")
    rerank_url: HttpUrl = HttpUrl("http://rerank")
