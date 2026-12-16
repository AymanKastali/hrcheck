"""Service addresses, the answer model and log output, read and validated from the environment.

Each entry point (api, worker, migrate) calls `Settings.settings_cached()` first, so a missing
or malformed variable stops it at startup instead of on the first request.
"""

from typing import Annotated, Literal

from pydantic import (
    BeforeValidator,
    Field,
    HttpUrl,
    RedisDsn,
    SecretStr,
    StringConstraints,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# Not empty, no spaces at either end; rejected, not trimmed, since Compose passes values as written.
type UnpaddedName = Annotated[str, StringConstraints(pattern=r"^\S(.*\S)?$")]

# Accepted in any case (info, INFO), as deployment tools write both.
type LogLevel = Annotated[
    Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], BeforeValidator(str.upper)
]
# json: one JSON object per line, for log collectors; console: colored text, for reading by hand.
type LogFormat = Literal["json", "console"]


class Settings(BaseSettings):
    """Defaults are the Compose service names; values Compose also reads are required.

    An empty variable counts as unset, so an optional one falls back to its default. Validation
    errors never echo the input, since it may be a secret; `redis_url` stays out of `repr` because
    it can carry a password.
    """

    model_config = SettingsConfigDict(frozen=True, env_ignore_empty=True, hide_input_in_errors=True)

    postgres_host: UnpaddedName = "postgres"
    postgres_user: UnpaddedName
    postgres_db: UnpaddedName
    postgres_password: SecretStr

    redis_url: RedisDsn = Field(default=RedisDsn("redis://redis:6379/0"), repr=False)

    ollama_url: HttpUrl = HttpUrl("http://ollama:11434")
    answer_model: UnpaddedName

    embed_url: HttpUrl = HttpUrl("http://embed")
    rerank_url: HttpUrl = HttpUrl("http://rerank")

    log_level: LogLevel = "INFO"
    log_format: LogFormat = "json"

    @field_validator("postgres_password")
    @classmethod
    def _reject_blank_password(cls, password: SecretStr) -> SecretStr:
        # Spaces inside or around a password are legal; only an all-space one is a mistake.
        is_blank = not password.get_secret_value().strip()
        if is_blank:
            message = "must not be empty or only spaces"
            raise ValueError(message)
        return password
