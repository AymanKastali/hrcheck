"""The environment `Settings` needs in tests: required variables set, optional ones cleared, so
values in the developer's shell never leak in."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

REQUIRED_VARIABLES = {
    "POSTGRES_USER": "hrcheck",
    "POSTGRES_DB": "hrcheck",
    "POSTGRES_PASSWORD": "s3cret",
    "ANSWER_MODEL": "qwen3.5:9b",
}
OPTIONAL_VARIABLE_NAMES = [
    "POSTGRES_HOST",
    "REDIS_URL",
    "OLLAMA_URL",
    "EMBED_URL",
    "RERANK_URL",
    "EMBED_BATCH_SIZE",
    "EMBED_TIMEOUT_SECONDS",
    "EMBED_MAX_ATTEMPTS",
    "RERANK_TIMEOUT_SECONDS",
    "RERANK_CANDIDATE_COUNT",
    "ANSWER_TIMEOUT_SECONDS",
    "UPLOADS_DIR",
    "LOG_LEVEL",
    "LOG_FORMAT",
]


def set_minimal_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED_VARIABLES.items():
        monkeypatch.setenv(name, value)
    for name in OPTIONAL_VARIABLE_NAMES:
        monkeypatch.delenv(name, raising=False)
