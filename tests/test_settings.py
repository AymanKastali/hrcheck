from pathlib import Path

import pytest
from pydantic import ValidationError
from settings_environment import REQUIRED_VARIABLES, set_minimal_settings_environment

from hrcheck.settings import TEI_MAX_CLIENT_BATCH_SIZE, Settings

DEFAULT_EMBED_BATCH_SIZE = 8  # well below TEI's limit of 32 texts per request
DEFAULT_EMBED_TIMEOUT_SECONDS = 120.0  # a batch takes tens of seconds on the CPU
DEFAULT_EMBED_MAX_ATTEMPTS = 3  # the first try and two retries
DEFAULT_RERANK_TIMEOUT_SECONDS = 15.0  # 20 sections took 9 s on the CPU
DEFAULT_RERANK_CANDIDATE_COUNT = 20  # STACK.md: rerank the top 20
DEFAULT_ANSWER_TIMEOUT_SECONDS = 60.0  # room for a cold model load


@pytest.fixture(autouse=True)
def required_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    set_minimal_settings_environment(monkeypatch)


def test_defaults_point_at_compose_services() -> None:
    settings = Settings()

    assert settings.postgres_host == "postgres"
    assert settings.postgres_user == "hrcheck"
    assert settings.postgres_db == "hrcheck"
    assert settings.postgres_password.get_secret_value() == "s3cret"
    assert str(settings.redis_url) == "redis://redis:6379/0"
    assert str(settings.ollama_url) == "http://ollama:11434/"
    assert settings.answer_model == "qwen3.5:9b"
    assert str(settings.embed_url) == "http://embed/"
    assert str(settings.rerank_url) == "http://rerank/"


def test_embed_requests_default_to_small_batches_and_three_attempts() -> None:
    settings = Settings()

    assert settings.embed_batch_size == DEFAULT_EMBED_BATCH_SIZE
    assert settings.embed_timeout_seconds == DEFAULT_EMBED_TIMEOUT_SECONDS
    assert settings.embed_max_attempts == DEFAULT_EMBED_MAX_ATTEMPTS


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EMBED_BATCH_SIZE", "0"),
        ("EMBED_BATCH_SIZE", str(TEI_MAX_CLIENT_BATCH_SIZE + 1)),  # TEI would refuse every request
        ("EMBED_TIMEOUT_SECONDS", "0"),
        ("EMBED_MAX_ATTEMPTS", "0"),
        ("EMBED_MAX_ATTEMPTS", "7"),  # waits would pass a minute
    ],
)
def test_out_of_range_embed_option_fails(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        Settings()


def test_embed_batch_size_may_reach_tei_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBED_BATCH_SIZE", str(TEI_MAX_CLIENT_BATCH_SIZE))

    assert Settings().embed_batch_size == TEI_MAX_CLIENT_BATCH_SIZE


def test_rerank_defaults_to_twenty_candidates_and_fifteen_seconds() -> None:
    settings = Settings()

    assert settings.rerank_timeout_seconds == DEFAULT_RERANK_TIMEOUT_SECONDS
    assert settings.rerank_candidate_count == DEFAULT_RERANK_CANDIDATE_COUNT


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RERANK_CANDIDATE_COUNT", "0"),
        ("RERANK_CANDIDATE_COUNT", str(TEI_MAX_CLIENT_BATCH_SIZE + 1)),  # TEI would refuse it
        ("RERANK_TIMEOUT_SECONDS", "0"),
    ],
)
def test_out_of_range_rerank_option_fails(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        Settings()


def test_rerank_candidate_count_may_reach_tei_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RERANK_CANDIDATE_COUNT", str(TEI_MAX_CLIENT_BATCH_SIZE))

    assert Settings().rerank_candidate_count == TEI_MAX_CLIENT_BATCH_SIZE


def test_answer_timeout_defaults_to_sixty_seconds() -> None:
    assert Settings().answer_timeout_seconds == DEFAULT_ANSWER_TIMEOUT_SECONDS


@pytest.mark.parametrize("value", ["0", "-1"])
def test_out_of_range_answer_timeout_fails(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ANSWER_TIMEOUT_SECONDS", value)

    with pytest.raises(ValidationError):
        Settings()


def test_logs_default_to_info_as_json() -> None:
    settings = Settings()

    assert settings.log_level == "INFO"
    assert settings.log_format == "json"


def test_log_level_accepts_lowercase(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "warning")

    assert Settings().log_level == "WARNING"


@pytest.mark.parametrize(("name", "value"), [("LOG_LEVEL", "VERBOSE"), ("LOG_FORMAT", "xml")])
def test_unknown_log_option_fails(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("name", REQUIRED_VARIABLES)
def test_missing_required_variable_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("blank_value", ["", "   "])
@pytest.mark.parametrize("name", REQUIRED_VARIABLES)
def test_blank_required_variable_fails(
    monkeypatch: pytest.MonkeyPatch, name: str, blank_value: str
) -> None:
    monkeypatch.setenv(name, blank_value)

    with pytest.raises(ValidationError):
        Settings()


def test_url_without_scheme_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBED_URL", "embed")

    with pytest.raises(ValidationError):
        Settings()


def test_password_is_hidden() -> None:
    settings = Settings()

    assert "s3cret" not in repr(settings)
    assert "s3cret" not in str(settings)


def test_password_in_redis_url_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:hunter2@redis:6379/0")

    settings = Settings()

    assert "hunter2" not in repr(settings)
    assert "hunter2" not in str(settings)


def test_password_in_malformed_redis_url_is_hidden_from_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://:hunter2@redis:notaport/0")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "hunter2" not in str(error.value)


def test_settings_are_read_only() -> None:
    settings = Settings()

    with pytest.raises(ValidationError):
        settings.answer_model = "other"  # ty: ignore[invalid-assignment]


def test_empty_optional_variable_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", "")

    settings = Settings()

    assert settings.postgres_host == "postgres"


def test_blank_optional_name_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", "   ")

    with pytest.raises(ValidationError):
        Settings()


def test_password_keeps_surrounding_spaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", " pass word ")

    settings = Settings()

    assert settings.postgres_password.get_secret_value() == " pass word "


@pytest.mark.parametrize("name", ["POSTGRES_HOST", "POSTGRES_USER", "POSTGRES_DB", "ANSWER_MODEL"])
def test_name_with_surrounding_spaces_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, " hrcheck ")

    with pytest.raises(ValidationError):
        Settings()


def test_uploads_live_in_the_uploads_volume() -> None:
    assert Settings().uploads_dir == Path("/uploads")


def test_uploads_dir_can_be_overridden(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))

    assert Settings().uploads_dir == tmp_path
