"""Stores one policy document and its chunks, replacing an earlier save under the same name."""

from typing import TYPE_CHECKING, Protocol

import structlog
from sqlalchemy import delete, func, insert
from sqlalchemy.dialects import postgresql

from hrcheck.storage.models import Chunk, Document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

    from hrcheck.document_metadata import DocumentMetadata

logger = structlog.get_logger(__name__)


class SectionToStore(Protocol):
    """What a chunk is made from; the splitter's `Section` matches it, pages `None` for DOCX."""

    @property
    def section_path(self) -> Sequence[str]: ...
    @property
    def page_start(self) -> int | None: ...
    @property
    def page_end(self) -> int | None: ...
    @property
    def text(self) -> str: ...


def save_document(
    session: Session,
    metadata: DocumentMetadata,
    sections: Sequence[SectionToStore],
    embeddings: Sequence[list[float]],
) -> int:
    """Stores the document in one transaction and returns its id, which a replace keeps.

    `embeddings[i]` is the vector of `sections[i]`. The session must have no transaction open;
    this commits on success and rolls back, then re-raises, on any error.
    """
    _check_inputs(sections, embeddings)
    with session.begin():
        document_id = _upsert_document(session, metadata)
        _replace_chunks(session, document_id, sections, embeddings)
    logger.info(
        "document saved",
        document_id=document_id,
        policy_name=metadata.policy_name,
        chunk_count=len(sections),
    )
    return document_id


def _check_inputs(sections: Sequence[SectionToStore], embeddings: Sequence[list[float]]) -> None:
    # An empty document cannot be found by search, and replacing a good one with it would lose it.
    if not sections:
        message = "a document needs at least one section"
        raise ValueError(message)
    if len(sections) != len(embeddings):
        message = f"got {len(sections)} sections but {len(embeddings)} embeddings"
        raise ValueError(message)


def _upsert_document(session: Session, metadata: DocumentMetadata) -> int:
    # The upsert locks the row, so a concurrent save of the same policy waits for this one.
    replacing_existing_policy = (
        postgresql.insert(Document)
        .values(policy_name=metadata.policy_name)
        .on_conflict_do_update(
            index_elements=[Document.policy_name], set_={"ingested_at": func.now()}
        )
    )
    return session.scalars(replacing_existing_policy.returning(Document.id)).one()


def _replace_chunks(
    session: Session,
    document_id: int,
    sections: Sequence[SectionToStore],
    embeddings: Sequence[list[float]],
) -> None:
    session.execute(delete(Chunk).where(Chunk.document_id == document_id))
    chunk_rows = [
        {
            "document_id": document_id,
            "position": position,
            # psycopg writes lists as Postgres arrays, but not tuples.
            "section_path": list(section.section_path),
            "page_start": section.page_start,
            "page_end": section.page_end,
            "text": section.text,
            "embedding": embedding,
        }
        for position, (section, embedding) in enumerate(zip(sections, embeddings, strict=True))
    ]
    session.execute(insert(Chunk), chunk_rows)
