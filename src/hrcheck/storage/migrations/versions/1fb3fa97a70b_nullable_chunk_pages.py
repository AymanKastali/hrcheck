"""nullable chunk pages

DOCX sections have no pages, so a chunk stores both pages as null rather than a made-up page.

Revision ID: 1fb3fa97a70b
Revises: 867d6895b9e4
Create Date: 2026-12-16 20:54:26.661655
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1fb3fa97a70b"
down_revision: str | Sequence[str] | None = "867d6895b9e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAGE_RANGE_CONSTRAINT = (
    "ck_chunks_valid_page_range"  # final name, as the naming convention gives it
)
NULLABLE_PAGE_RANGE = (
    "(page_start IS NULL AND page_end IS NULL)"
    " OR (page_start IS NOT NULL AND page_end IS NOT NULL"
    " AND page_start >= 1 AND page_end >= page_start)"
)
REQUIRED_PAGE_RANGE = "page_start >= 1 AND page_end >= page_start"


def upgrade() -> None:
    op.alter_column("chunks", "page_start", existing_type=sa.Integer(), nullable=True)
    op.alter_column("chunks", "page_end", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint(op.f(PAGE_RANGE_CONSTRAINT), "chunks", type_="check")
    op.create_check_constraint(op.f(PAGE_RANGE_CONSTRAINT), "chunks", NULLABLE_PAGE_RANGE)


def downgrade() -> None:
    # Deletes nothing: with DOCX chunks stored, Postgres refuses NOT NULL and the downgrade fails.
    op.drop_constraint(op.f(PAGE_RANGE_CONSTRAINT), "chunks", type_="check")
    op.create_check_constraint(op.f(PAGE_RANGE_CONSTRAINT), "chunks", REQUIRED_PAGE_RANGE)
    op.alter_column("chunks", "page_end", existing_type=sa.Integer(), nullable=False)
    op.alter_column("chunks", "page_start", existing_type=sa.Integer(), nullable=False)
