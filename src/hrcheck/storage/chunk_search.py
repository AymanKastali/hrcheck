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
    # Only the citation columns: a whole Chunk would also load its embedding and search vector.
    nearest_chunks = (
        select(
            Chunk.id,
            Document.policy_name,
            Chunk.section_path,
            Chunk.page_start,
            Chunk.page_end,
            Chunk.text,
        )
        .join(Chunk.document)
        .order_by(Chunk.embedding.cosine_distance(query_embedding))
        .limit(limit)
    )
    citation_rows = session.execute(nearest_chunks)
    return [
        ChunkMatch(
            chunk_id=chunk_id,
            policy_name=policy_name,
            section_path=tuple(section_path),
            page_start=page_start,
            page_end=page_end,
            text=text,
        )
        for chunk_id, policy_name, section_path, page_start, page_end, text in citation_rows
    ]
