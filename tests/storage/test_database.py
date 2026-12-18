import pytest
from sqlalchemy import URL, make_url

from hrcheck.settings import Settings
from hrcheck.storage.database import create_database_engine, database_url

PASSWORD = "p@ss/w:rd"
SETTINGS = Settings(
    postgres_user="hrcheck",
    postgres_db="hrcheck",
    postgres_password=PASSWORD,
    answer_model="qwen3.5:9b",
)


@pytest.fixture
def url() -> URL:
    settings = Settings(
        postgres_host="postgres",
        postgres_user="hrcheck",
        postgres_db="hrcheck",
        postgres_password=PASSWORD,
        answer_model="qwen3.5:9b",
    )
    return database_url(settings)


def test_url_uses_psycopg_driver(url: URL) -> None:
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "postgres"
    assert url.database == "hrcheck"
    assert url.username == "hrcheck"


def test_password_with_special_characters_round_trips(url: URL) -> None:
    assert url.password == PASSWORD
    assert make_url(url.render_as_string(hide_password=False)).password == PASSWORD


def test_password_is_hidden_in_str(url: URL) -> None:
    assert "p@ss" not in str(url)


def test_engine_hides_parameters_and_pre_pings() -> None:
    settings = Settings(
        postgres_user="hrcheck",
        postgres_db="hrcheck",
        postgres_password=PASSWORD,
        answer_model="qwen3.5:9b",
    )

    engine = create_database_engine(settings)

    assert engine.hide_parameters is True
    assert engine.pool._pre_ping is True  # noqa: SLF001 - no public accessor for the pool option
    assert engine.url.set(query={}) == database_url(settings)


def test_engine_gives_up_connecting_after_a_few_seconds() -> None:
    engine = create_database_engine(SETTINGS)

    assert engine.url.query["connect_timeout"] == "5"
    assert "options" not in engine.url.query


def test_engine_can_limit_each_statement() -> None:
    engine = create_database_engine(SETTINGS, statement_timeout_seconds=10)

    assert engine.url.query["options"] == "-c statement_timeout=10000"
