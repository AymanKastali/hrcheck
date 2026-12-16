import pytest
from sqlalchemy import URL, make_url

from hrcheck.settings import Settings
from hrcheck.storage.database import database_url

PASSWORD = "p@ss/w:rd"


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
