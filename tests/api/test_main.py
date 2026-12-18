from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from settings_environment import set_minimal_settings_environment

from hrcheck.api import __main__ as api_main
from hrcheck.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[Any, dict[str, Any]]]]:
    """What `uvicorn.run` was called with, instead of serving."""
    calls: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setattr(
        api_main.uvicorn, "run", lambda app, **options: calls.append((app, options))
    )
    set_minimal_settings_environment(monkeypatch)
    Settings.settings_clear_cache()
    yield calls
    Settings.settings_clear_cache()


def test_main_serves_the_app_on_every_container_interface(
    served: list[tuple[Any, dict[str, Any]]],
) -> None:
    api_main.main()

    ((app, options),) = served
    assert isinstance(app, FastAPI)
    # log_config None: uvicorn's lines go through configure_logging like every other service's.
    assert options == {"host": "0.0.0.0", "port": 8000, "log_config": None}  # noqa: S104


def test_main_stops_on_missing_setting(
    served: list[tuple[Any, dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANSWER_MODEL")

    with pytest.raises(ValidationError):
        api_main.main()

    assert served == []
