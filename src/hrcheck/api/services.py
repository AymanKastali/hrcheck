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

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    import httpx
    from langchain_core.documents import Document
    from langchain_core.retrievers import BaseRetriever

    from hrcheck.grounding.grounded_answer import GroundedAnswer
    from hrcheck.settings import Settings

# The two searches take milliseconds; a stuck query or lock must not hold a waiting person.
QUESTION_STATEMENT_TIMEOUT_SECONDS = 10


class Answerer(Protocol):
    """Turns a question and its policy sections into a grounded answer."""

    def answer(self, question: str, sections: Sequence[Document]) -> GroundedAnswer: ...


@dataclass(frozen=True)
class QuestionAnswerer:
    """Finds the sections for a question, then answers from them."""

    retriever: BaseRetriever
    answerer: Answerer

    def answer(self, question: str) -> GroundedAnswer:
        """The cited sentences that answer `question`, or a refusal."""
        sections = self.retriever.invoke(question)
        return self.answerer.answer(question, sections)


@contextmanager
def open_question_answerer(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> Generator[QuestionAnswerer]:
    """Build the services from `settings`; close them on exit, or if building one fails.

    `transport` replaces the network, for tests.
    """
    with ExitStack() as cleanup:
        engine = create_database_engine(
            settings, statement_timeout_seconds=QUESTION_STATEMENT_TIMEOUT_SECONDS
        )
        cleanup.callback(engine.dispose)
        embedding_client = cleanup.enter_context(EmbeddingClient.for_questions(settings, transport))
        rerank_client = cleanup.enter_context(RerankClient.from_settings(settings, transport))
        retriever = PolicyRetriever(
            session_factory=sessionmaker(engine),
            embedding_client=embedding_client,
            rerank_client=rerank_client,
            rerank_candidate_count=settings.rerank_candidate_count,
        )
        answerer = PolicyAnswerer.from_settings(settings, transport)
        yield QuestionAnswerer(retriever=retriever, answerer=answerer)
