"""The parts `POST /ask` needs to answer a question, built once per process and closed at
shutdown: the database engine, the two TEI clients, the retriever and the answerer."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from sqlalchemy.orm import sessionmaker

from hrcheck.embedding import EmbeddingClient
from hrcheck.grounding.grounded_answer import PolicyAnswerer
from hrcheck.retriever.policy_retriever import PolicyRetriever
from hrcheck.retriever.reranking import RerankClient
from hrcheck.storage.database import create_database_engine
from hrcheck.tei_service import http_client_for

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    import httpx
    from langchain_core.documents import Document
    from langchain_core.retrievers import BaseRetriever

    from hrcheck.grounding.grounded_answer import GroundedAnswer
    from hrcheck.settings import Settings

# One short text embeds in well under a second on the CPU. A product budget, like reranking's,
# not an operator setting.
QUESTION_EMBED_TIMEOUT_SECONDS = 10.0


class Answerer(Protocol):
    """Turns a question and its policy sections into a grounded answer."""

    def answer(self, question: str, sections: Sequence[Document]) -> GroundedAnswer: ...


@dataclass(frozen=True)
class AskServices:
    """Finds the sections for a question, then answers from them."""

    retriever: BaseRetriever
    answerer: Answerer

    def answer(self, question: str) -> GroundedAnswer:
        """The cited sentences that answer `question`, or a refusal."""
        sections = self.retriever.invoke(question)
        return self.answerer.answer(question, sections)


@contextmanager
def open_ask_services(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> Generator[AskServices]:
    """Build the services from `settings`; close them on exit, or if building one fails.

    `transport` replaces the network, for tests.
    """
    with ExitStack() as cleanup:
        engine = create_database_engine(settings)
        cleanup.callback(engine.dispose)
        embedding_client = cleanup.enter_context(_question_embedding_client(settings, transport))
        rerank_client = cleanup.enter_context(RerankClient.from_settings(settings, transport))
        retriever = PolicyRetriever(
            session_factory=sessionmaker(engine),
            embedding_client=embedding_client,
            rerank_client=rerank_client,
            rerank_candidate_count=settings.rerank_candidate_count,
        )
        answerer = PolicyAnswerer.from_settings(settings, transport)
        yield AskServices(retriever=retriever, answerer=answerer)


def _question_embedding_client(
    settings: Settings, transport: httpx.BaseTransport | None
) -> EmbeddingClient:
    http_client = http_client_for(
        settings.embed_url, timeout_seconds=QUESTION_EMBED_TIMEOUT_SECONDS, transport=transport
    )
    # One question is one text; a person is waiting, so one attempt, not the ingestion client's
    # retries (about 6 minutes on an outage).
    return EmbeddingClient(http_client, batch_size=1, max_attempts=1)
