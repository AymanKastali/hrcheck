"""Finds the stored chunks that best match a question, with what a citation needs."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select

from hrcheck.storage.models import Chunk, Document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session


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
    """Returns up to `limit` chunks across all documents, nearest first; reads only."""
    if limit < 1:
        message = f"limit must be at least 1, got {limit}"
        raise ValueError(message)
    # Cosine distance is the operator the HNSW index is built for, so the index serves this query.
    nearest_chunks = (
        select(Chunk, Document.policy_name)
        .join(Chunk.document)
        .order_by(Chunk.embedding.cosine_distance(query_embedding))
        .limit(limit)
    )
    rows = session.execute(nearest_chunks)
    return [_chunk_match_from(chunk, policy_name) for chunk, policy_name in rows]


def _chunk_match_from(chunk: Chunk, policy_name: str) -> ChunkMatch:
    return ChunkMatch(
        chunk_id=chunk.id,
        policy_name=policy_name,
        section_path=tuple(chunk.section_path),
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        text=chunk.text,
    )
