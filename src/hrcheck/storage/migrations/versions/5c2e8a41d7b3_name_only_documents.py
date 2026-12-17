"""name-only documents

A document is now identified by its policy name alone: no versions, dates, country or groups.

Revision ID: 5c2e8a41d7b3
Revises: 1fb3fa97a70b
Create Date: 2026-12-17 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5c2e8a41d7b3"
down_revision: str | Sequence[str] | None = "1fb3fa97a70b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Several versions of one policy may be stored; the latest ingested one is kept.
DELETE_OLDER_VERSIONS = """
    DELETE FROM documents older USING documents newer
    WHERE older.policy_name = newer.policy_name
      AND (older.ingested_at, older.id) < (newer.ingested_at, newer.id)
"""


def upgrade() -> None:
    op.execute(DELETE_OLDER_VERSIONS)
    op.drop_constraint(op.f("ck_documents_has_employee_groups"), "documents", type_="check")
    op.drop_constraint(op.f("uq_documents_policy_name_version"), "documents", type_="unique")
    for column in ("version", "effective_date", "country", "employee_groups"):
        op.drop_column("documents", column)
    op.create_unique_constraint(op.f("uq_documents_policy_name"), "documents", ["policy_name"])


def downgrade() -> None:
    # The dropped tags cannot be made up, so stored documents are deleted and must be re-ingested.
    op.execute("DELETE FROM documents")
    op.drop_constraint(op.f("uq_documents_policy_name"), "documents", type_="unique")
    op.add_column("documents", sa.Column("version", sa.Text(), nullable=False))
    op.add_column("documents", sa.Column("effective_date", sa.Date(), nullable=False))
    op.add_column("documents", sa.Column("country", sa.Text(), nullable=False))
    op.add_column(
        "documents", sa.Column("employee_groups", postgresql.ARRAY(sa.Text()), nullable=False)
    )
    op.create_unique_constraint(
        op.f("uq_documents_policy_name_version"), "documents", ["policy_name", "version"]
    )
    op.create_check_constraint(
        op.f("ck_documents_has_employee_groups"), "documents", "cardinality(employee_groups) > 0"
    )
