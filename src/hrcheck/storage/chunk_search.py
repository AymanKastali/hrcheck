"""Finds the stored chunks that best match a question, with what a citation needs."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY

from hrcheck.storage.models import TEXT_SEARCH_CONFIG, Chunk, Document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy import ColumnElement, Select
    from sqlalchemy.engine import Row
    from sqlalchemy.orm import Session

# chunk_id, policy_name, section_path, page_start, page_end, text
type CitationColumns = tuple[int, str, list[str], int | None, int | None, str]


@dataclass(frozen=True)
class ChunkMatch:
    """One found chunk; `chunk_id` is what an answer cites, pages are `None` for DOCX."""

    chunk_id: int
    policy_name: str
    section_path: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    text: str


def search_by_vector(
    session: Session, query_embedding: Sequence[float], *, limit: int
) -> list[ChunkMatch]:
    """Returns up to `limit` chunks across all documents, nearest first.

    Only reads, but leaves the session's transaction open; the caller ends it.
    """
    _reject_limit_below_one(limit)
    # Cosine distance is the operator the HNSW index is built for, so the index serves this query.
    nearest_chunks_query = (
        _select_citation_columns()
        .order_by(Chunk.embedding.cosine_distance(query_embedding))
        .limit(limit)
    )
    return [_to_chunk_match(row) for row in session.execute(nearest_chunks_query)]


def search_by_keywords(session: Session, question: str, *, limit: int) -> list[ChunkMatch]:
    """Returns up to `limit` chunks across all documents that share a word with `question`.

    Chunks sharing more of its words come first. A question with only stop words matches nothing.
    Only reads, but leaves the session's transaction open; the caller ends it.
    """
    _reject_limit_below_one(limit)
    any_question_word = _any_word_of(question)
    shares_a_question_word = Chunk.search_vector.bool_op("@@")(any_question_word)
    keyword_rank = func.ts_rank(Chunk.search_vector, any_question_word)
    best_keyword_matches_query = (
        _select_citation_columns()
        .where(shares_a_question_word)
        .order_by(keyword_rank.desc(), Chunk.id)
        .limit(limit)
    )
    return [_to_chunk_match(row) for row in session.execute(best_keyword_matches_query)]


def _reject_limit_below_one(limit: int) -> None:
    if limit < 1:
        message = f"limit must be at least 1, got {limit}"
        raise ValueError(message)


def _select_citation_columns() -> Select[*CitationColumns]:
    # Only the citation columns: a whole Chunk would also load its embedding and search vector.
    return select(
        Chunk.id.label("chunk_id"),
        Document.policy_name,
        Chunk.section_path,
        Chunk.page_start,
        Chunk.page_end,
        Chunk.text,
    ).join(Chunk.document)


def _to_chunk_match(row: Row[*CitationColumns]) -> ChunkMatch:
    return ChunkMatch(
        chunk_id=row.chunk_id,
        policy_name=row.policy_name,
        section_path=tuple(row.section_path),
        page_start=row.page_start,
        page_end=row.page_end,
        text=row.text,
    )


def _any_word_of(question: str) -> ColumnElement[str]:
    # plainto_tsquery joins the words with `&` (all must match); `|` lets any one match. Words are
    # quoted ('a' & 'b'), so swapping only `' & '` leaves an `&` inside a word, as in a URL, alone.
    every_word = func.plainto_tsquery(cast(TEXT_SEARCH_CONFIG, REGCONFIG), question)
    any_word = func.replace(cast(every_word, Text), "' & '", "' | '")
    return cast(any_word, TSQUERY)
