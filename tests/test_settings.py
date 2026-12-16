import pytest
from pydantic import ValidationError

from hrcheck.settings import Settings

REQUIRED_VARIABLES = {
    "POSTGRES_USER": "hrcheck",
    "POSTGRES_DB": "hrcheck",
    "POSTGRES_PASSWORD": "s3cret",
    "ANSWER_MODEL": "qwen3.5:9b",
}
OPTIONAL_VARIABLE_NAMES = ["POSTGRES_HOST", "REDIS_URL", "OLLAMA_URL", "EMBED_URL", "RERANK_URL"]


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


@pytest.mark.parametrize("name", REQUIRED_VARIABLES)
def test_missing_required_variable_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("name", REQUIRED_VARIABLES)
def test_empty_required_variable_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "")

    with pytest.raises(ValidationError):
        Settings()


def test_url_without_scheme_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBED_URL", "embed")

    with pytest.raises(ValidationError):
        Settings()


def test_password_is_hidden() -> None:
    settings = Settings()

    assert "s3cret" not in repr(settings)


def test_settings_are_read_only() -> None:
    settings = Settings()

    with pytest.raises(ValidationError):
        settings.answer_model = "other"  # ty: ignore[invalid-assignment]


def test_empty_optional_variable_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", "")

    settings = Settings()

    assert settings.postgres_host == "postgres"
