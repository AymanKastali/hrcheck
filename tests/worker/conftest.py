"""Settings with a temporary uploads directory, and an embed client that needs no network."""

from typing import TYPE_CHECKING, Self

import pytest
from settings_environment import set_minimal_settings_environment

from hrcheck.settings import Settings
from hrcheck.storage.models import EMBEDDING_DIMENSIONS

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path


@pytest.fixture(autouse=True)
def uploads_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    set_minimal_settings_environment(monkeypatch)
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    Settings.settings_clear_cache()
    yield tmp_path
    Settings.settings_clear_cache()


class FakeEmbeddingClient:
    """Answers every text with the same vector and remembers what it was asked to embed."""

    embedded_texts: list[str]

    def __init__(self) -> None:
        self.embedded_texts = []

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:  # noqa: ARG003 - same signature as the real one
        return cls()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded_texts.extend(texts)
        return [[0.1] * EMBEDDING_DIMENSIONS for _ in texts]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass


@pytest.fixture
def fake_embedding(monkeypatch: pytest.MonkeyPatch) -> type[FakeEmbeddingClient]:
    monkeypatch.setattr("hrcheck.worker.tasks.EmbeddingClient", FakeEmbeddingClient)
    return FakeEmbeddingClient
