"""Finds the policy sections most likely to answer a question: hybrid search, rank fusion,
then reranking, as LangChain documents that carry what a citation needs.

Logs never carry the question or a section's text.
"""

from typing import TYPE_CHECKING, override

import structlog
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from hrcheck.embedding import EmbeddingClient
from hrcheck.retriever.rank_fusion import fuse_by_reciprocal_rank
from hrcheck.retriever.reranking import RerankClient, RerankError
from hrcheck.settings import RerankCandidateCount
from hrcheck.storage.chunk_search import ChunkMatch, search_by_keywords, search_by_vector

if TYPE_CHECKING:
    from langchain_core.callbacks import CallbackManagerForRetrieverRun

# STACK.md: each search returns 20, the reranker keeps 6. 6 sets the size of the grounding
# prompt, a product decision rather than an operator's.
SEARCH_LIMIT = 20
KEPT_SECTION_COUNT = 6

logger = structlog.get_logger(__name__)


class PolicyRetriever(BaseRetriever):
    """Turns a question into the `KEPT_SECTION_COUNT` best policy sections, best first.

    Falls back to the fused search order when reranking fails. An embed or database failure
    raises: without the question's vector or the database there is nothing to fall back to.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    session_factory: sessionmaker[Session]
    embedding_client: EmbeddingClient
    rerank_client: RerankClient
    rerank_candidate_count: RerankCandidateCount

    @override
    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        candidates = self._search_candidates(query)
        if not candidates:
            _log_retrieval(candidates, kept_sections=[], is_reranked=False)
            return []
        try:
            best_first = self._rerank(query, candidates)
            is_reranked = True
        except RerankError as error:
            logger.warning("rerank failed, using fused order", failure=str(error))
            best_first = candidates
            is_reranked = False
        kept_sections = best_first[:KEPT_SECTION_COUNT]
        _log_retrieval(candidates, kept_sections=kept_sections, is_reranked=is_reranked)
        return [_to_document(section) for section in kept_sections]

    def _search_candidates(self, question: str) -> list[ChunkMatch]:
        """The first `rerank_candidate_count` sections of both searches, fused by rank."""
        (question_vector,) = self.embedding_client.embed([question])
        # Closed before reranking, so no connection is held during the slow call.
        with self.session_factory() as session:
            vector_matches = search_by_vector(session, question_vector, limit=SEARCH_LIMIT)
            keyword_matches = search_by_keywords(session, question, limit=SEARCH_LIMIT)
        fused_matches = fuse_by_reciprocal_rank(vector_matches, keyword_matches)
        return fused_matches[: self.rerank_candidate_count]

    def _rerank(self, question: str, candidates: list[ChunkMatch]) -> list[ChunkMatch]:
        """`candidates`, most relevant to `question` first, or raise `RerankError`."""
        candidate_texts = [candidate.text for candidate in candidates]
        best_first_indexes = self.rerank_client.rerank(question, candidate_texts)
        return [candidates[index] for index in best_first_indexes]


def _log_retrieval(
    candidates: list[ChunkMatch], *, kept_sections: list[ChunkMatch], is_reranked: bool
) -> None:
    # Counts only: never the question or a section's text.
    logger.info(
        "policy sections retrieved",
        candidate_count=len(candidates),
        kept_count=len(kept_sections),
        reranked=is_reranked,
    )


def _to_document(section: ChunkMatch) -> Document:
    # Plain JSON types, so tools and traces can serialise the metadata.
    citation = {
        "chunk_id": section.chunk_id,
        "policy_name": section.policy_name,
        "section_path": list(section.section_path),
        "page_start": section.page_start,
        "page_end": section.page_end,
    }
    return Document(id=str(section.chunk_id), page_content=section.text, metadata=citation)
