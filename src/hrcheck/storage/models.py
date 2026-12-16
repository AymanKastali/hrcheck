"""The policy documents and the searchable chunks cut from them."""

from datetime import date, datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBEDDING_DIMENSIONS = 1024  # bge-m3's output size

# DOCX sections have no pages, so both are null. A CHECK passes when it evaluates to NULL, so
# without the IS NOT NULL tests a chunk with only one page would be accepted.
VALID_PAGE_RANGE = (
    "(page_start IS NULL AND page_end IS NULL)"
    " OR (page_start IS NOT NULL AND page_end IS NOT NULL"
    " AND page_start >= 1 AND page_end >= page_start)"
)

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared metadata; its naming convention fixes every index and constraint name."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Document(Base):
    """One version of one policy, with the tags search filters on."""

    __tablename__ = "documents"
    __table_args__ = (
        # One row per policy version; ingestion (2.6) replaces an existing version.
        UniqueConstraint("policy_name", "version"),
        CheckConstraint("cardinality(employee_groups) > 0", name="has_employee_groups"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    policy_name: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(Text)
    effective_date: Mapped[date]
    country: Mapped[str] = mapped_column(Text)
    employee_groups: Mapped[list[str]] = mapped_column(ARRAY(Text))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    chunks: Mapped[list[Chunk]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )


class Chunk(Base):
    """One section of a document; its `id` is what answers cite."""

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        CheckConstraint(VALID_PAGE_RANGE, name="valid_page_range"),
        Index(
            None,
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},  # bge-m3 vectors compare by cosine
        ),
        Index(None, "search_vector", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    section_path: Mapped[list[str]] = mapped_column(ARRAY(Text))
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIMENSIONS))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True)
    )

    document: Mapped[Document] = relationship(back_populates="chunks")
