import pytest
from pydantic import ValidationError

from hrcheck.settings import Settings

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
    "LOG_LEVEL",
    "LOG_FORMAT",
]


@pytest.fixture(autouse=True)
def required_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED_VARIABLES.items():
        monkeypatch.setenv(name, value)
    for name in OPTIONAL_VARIABLE_NAMES:
        monkeypatch.delenv(name, raising=False)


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
