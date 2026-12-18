"""Service addresses, the answer model, the uploads directory and log output, read and validated
from the environment.

Each entry point (api, worker, migrate) calls `Settings.settings_cached()` first, so a missing
or malformed variable stops it at startup instead of on the first request.
"""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BeforeValidator,
    Field,
    HttpUrl,
    PositiveFloat,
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
# TEI's default MAX_CLIENT_BATCH_SIZE, unchanged in compose.yaml; larger requests are refused.
TEI_MAX_CLIENT_BATCH_SIZE = 32
type EmbedBatchSize = Annotated[int, Field(ge=1, le=TEI_MAX_CLIENT_BATCH_SIZE)]
# Capped like the embed batch: TEI refuses to rerank more texts per request.
type RerankCandidateCount = Annotated[int, Field(ge=1, le=TEI_MAX_CLIENT_BATCH_SIZE)]
# The cap keeps the waits between retries under a minute (backoff in hrcheck.embedding).
type EmbedAttempts = Annotated[int, Field(ge=1, le=6)]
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
    # Above the 25 s answer target: a cold model load adds seconds. The target itself is measured
    # by the evals; this only catches a hung server.
    answer_timeout_seconds: PositiveFloat = 60.0

    embed_url: HttpUrl = HttpUrl("http://embed")
    rerank_url: HttpUrl = HttpUrl("http://rerank")

    # Reranking runs while a person waits on the 25 s answer budget; 20 sections took 9 s on the
    # CPU. Tunable because STACK.md §7 says to rerank fewer if the real timing eats the budget.
    rerank_timeout_seconds: PositiveFloat = 15.0
    rerank_candidate_count: RerankCandidateCount = 20

    # Smaller than TEI allows: each request stays well inside the timeout on the CPU, and a retry
    # repeats less work.
    embed_batch_size: EmbedBatchSize = 8
    embed_timeout_seconds: PositiveFloat = 120.0
    embed_max_attempts: EmbedAttempts = 3

    # Uploaded files, named by upload ID; the Compose `uploads` volume.
    uploads_dir: Path = Path("/uploads")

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
