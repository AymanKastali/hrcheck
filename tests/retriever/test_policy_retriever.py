import json
from typing import TYPE_CHECKING

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.orm import sessionmaker
from structlog.testing import capture_logs

from hrcheck.document_metadata import DocumentMetadata
from hrcheck.embedding import EmbeddingClient, EmbeddingError
from hrcheck.ingestion.splitting import Section
from hrcheck.retriever.policy_retriever import KEPT_SECTION_COUNT, SEARCH_LIMIT, PolicyRetriever
from hrcheck.retriever.rank_fusion import fuse_by_reciprocal_rank
from hrcheck.retriever.reranking import RerankClient
from hrcheck.settings import TEI_MAX_CLIENT_BATCH_SIZE
from hrcheck.storage.chunk_repository import save_document
from hrcheck.storage.chunk_search import search_by_keywords, search_by_vector
from hrcheck.storage.models import EMBEDDING_DIMENSIONS

if TYPE_CHECKING:
    from collections.abc import Callable

    from langchain_core.documents import Document
    from sqlalchemy import Connection
    from sqlalchemy.orm import Session

type Handler = Callable[[httpx.Request], httpx.Response]

QUESTION_AXIS = 1
# Made up; the question shares "vacation" with every section, so keyword search matches them all.
QUESTION = "secret vacation question"
STOP_WORD_QUESTION = "what is it?"
EIGHT_SECTIONS = [
    Section(("Leave", f"Part {number}"), number, number + 1, f"Vacation rule {number}.")
    for number in range(1, 9)
]


def one_hot(axis: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[axis] = 1.0
    return vector


def leaning_towards(axis: int, weight: float) -> list[float]:
    vector = one_hot(0)
    vector[axis] = weight
    return vector


def save_sections(session: Session, sections: list[Section]) -> None:
    # Earlier sections lean more towards the question, so vector search keeps their order.
    vectors = [
        leaning_towards(QUESTION_AXIS, float(len(sections) - position))
        for position in range(len(sections))
    ]
    save_document(session, DocumentMetadata(policy_name="Leave policy"), sections, vectors)
    session.flush()


def embed_service(request: httpx.Request) -> httpx.Response:
    question_count = len(json.loads(request.content)["inputs"])
    return httpx.Response(200, json=[one_hot(QUESTION_AXIS)] * question_count)


def reversing_rerank_service(received_texts: list[list[str]]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["texts"]
        received_texts.append(texts)
        scores = [{"index": index, "score": float(index)} for index in range(len(texts))]
        return httpx.Response(200, json=scores)

    return handler


def answer_with(status_code: int) -> Handler:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "failed"})

    return handler


def retriever_for(
    connection: Connection,
    rerank_service: Handler,
    *,
    embed: Handler = embed_service,
    rerank_candidate_count: int = 20,
) -> PolicyRetriever:
    embed_client = EmbeddingClient(
        httpx.Client(base_url="http://embed", transport=httpx.MockTransport(embed)),
        batch_size=8,
        max_attempts=1,
    )
    rerank_client = RerankClient(
        httpx.Client(base_url="http://rerank", transport=httpx.MockTransport(rerank_service))
    )
    return PolicyRetriever(
        session_factory=sessionmaker(bind=connection, join_transaction_mode="create_savepoint"),
        embedding_client=embed_client,
        rerank_client=rerank_client,
        rerank_candidate_count=rerank_candidate_count,
    )


def texts_of(documents: list[Document]) -> list[str]:
    return [document.page_content for document in documents]


def test_returns_reranked_documents_with_citation_metadata(
    session: Session, connection: Connection
) -> None:
    save_sections(session, EIGHT_SECTIONS)
    received_texts: list[list[str]] = []
    retriever = retriever_for(connection, reversing_rerank_service(received_texts))

    documents = retriever.invoke(QUESTION)

    (sent_texts,) = received_texts
    assert texts_of(documents) == list(reversed(sent_texts))[:KEPT_SECTION_COUNT]
    best = documents[0]
    (best_match,) = [
        match
        for match in search_by_vector(session, one_hot(QUESTION_AXIS), limit=SEARCH_LIMIT)
        if match.text == best.page_content
    ]
    assert best.id == str(best_match.chunk_id)
    assert best.metadata == {
        "chunk_id": best_match.chunk_id,
        "policy_name": "Leave policy",
        "section_path": list(best_match.section_path),
        "page_start": best_match.page_start,
        "page_end": best_match.page_end,
    }


def test_sends_only_top_candidates_to_reranker(session: Session, connection: Connection) -> None:
    save_sections(session, EIGHT_SECTIONS)
    received_texts: list[list[str]] = []
    retriever = retriever_for(
        connection, reversing_rerank_service(received_texts), rerank_candidate_count=3
    )

    documents = retriever.invoke(QUESTION)

    fused = fuse_by_reciprocal_rank(
        search_by_vector(session, one_hot(QUESTION_AXIS), limit=SEARCH_LIMIT),
        search_by_keywords(session, QUESTION, limit=SEARCH_LIMIT),
    )
    top_three_texts = [match.text for match in fused[:3]]
    assert received_texts == [top_three_texts]
    assert texts_of(documents) == list(reversed(top_three_texts))


def test_rerank_failure_falls_back_to_fused_order(session: Session, connection: Connection) -> None:
    save_sections(session, EIGHT_SECTIONS)
    retriever = retriever_for(connection, answer_with(503))

    with capture_logs() as events:
        documents = retriever.invoke(QUESTION)

    fused = fuse_by_reciprocal_rank(
        search_by_vector(session, one_hot(QUESTION_AXIS), limit=SEARCH_LIMIT),
        search_by_keywords(session, QUESTION, limit=SEARCH_LIMIT),
    )
    assert texts_of(documents) == [match.text for match in fused[:KEPT_SECTION_COUNT]]
    (warning,) = [event for event in events if event["log_level"] == "warning"]
    for secret in [QUESTION, *(section.text for section in EIGHT_SECTIONS)]:
        assert secret not in str(warning)
        assert secret not in str(events)


def test_no_matches_return_nothing_without_reranking(connection: Connection) -> None:
    received_texts: list[list[str]] = []
    retriever = retriever_for(connection, reversing_rerank_service(received_texts))

    with capture_logs() as events:
        assert retriever.invoke(STOP_WORD_QUESTION) == []

    assert received_texts == []
    (retrieved,) = [event for event in events if event["event"] == "policy sections retrieved"]
    assert retrieved["reranked"] is False


def test_stop_word_question_still_uses_vector_matches(
    session: Session, connection: Connection
) -> None:
    three_sections = EIGHT_SECTIONS[:3]
    save_sections(session, three_sections)
    retriever = retriever_for(connection, reversing_rerank_service([]))

    documents = retriever.invoke(STOP_WORD_QUESTION)

    assert len(documents) == len(three_sections)


def test_fewer_candidates_than_kept_count_all_return(
    session: Session, connection: Connection
) -> None:
    two_sections = EIGHT_SECTIONS[:2]
    save_sections(session, two_sections)
    received_texts: list[list[str]] = []
    retriever = retriever_for(connection, reversing_rerank_service(received_texts))

    documents = retriever.invoke(QUESTION)

    (sent_texts,) = received_texts
    assert texts_of(documents) == list(reversed(sent_texts))
    assert len(documents) == len(two_sections)


def test_embed_failure_raises(connection: Connection) -> None:
    retriever = retriever_for(connection, reversing_rerank_service([]), embed=answer_with(400))

    with pytest.raises(EmbeddingError):
        retriever.invoke(QUESTION)


@pytest.mark.parametrize("rerank_candidate_count", [0, -1, TEI_MAX_CLIENT_BATCH_SIZE + 1])
def test_out_of_range_candidate_count_is_rejected(
    connection: Connection, rerank_candidate_count: int
) -> None:
    with pytest.raises(ValidationError):
        retriever_for(
            connection,
            reversing_rerank_service([]),
            rerank_candidate_count=rerank_candidate_count,
        )
