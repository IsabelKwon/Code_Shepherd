"""add RBAC permission metadata columns

Revision ID: 004
Revises: 003
Create Date: 2026-06-10

Existing columns are not changed. Only the columns below are added:
  documents: department_id, user_id, permission_level, visibility
  chunks:    department_id, permission_level

Defaults:
  permission_level = 'public'  (backward compatible with existing documents — keeps RAG search)
  visibility       = 'all'     (keeps existing documents visible in search)
  department_id    = NULL      (open company-wide)
  user_id          = NULL      (uploaded by the system)
"""
from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # documents — add 4
    op.add_column(
        "documents",
        sa.Column("department_id", sa.String(100), nullable=True),
    )
    op.add_column(
        "documents",
        sa.Column("user_id", sa.String(100), nullable=True),
    )
    op.add_column(
        "documents",
        sa.Column(
            "permission_level",
            sa.String(20),
            nullable=False,
            server_default="public",
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "visibility",
            sa.String(20),
            nullable=False,
            server_default="all",
        ),
    )

    # chunks — add 2 (no user_id — chunk-level owner not needed)
    op.add_column(
        "chunks",
        sa.Column("department_id", sa.String(100), nullable=True),
    )
    op.add_column(
        "chunks",
        sa.Column(
            "permission_level",
            sa.String(20),
            nullable=False,
            server_default="public",
        ),
    )

    # Indexes for search filtering performance
    op.create_index(
        "ix_documents_department_id",
        "documents",
        ["department_id"],
    )
    op.create_index(
        "ix_chunks_department_id",
        "chunks",
        ["department_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_department_id", table_name="chunks")
    op.drop_index("ix_documents_department_id", table_name="documents")

    op.drop_column("chunks", "permission_level")
    op.drop_column("chunks", "department_id")

    op.drop_column("documents", "visibility")
    op.drop_column("documents", "permission_level")
    op.drop_column("documents", "user_id")
    op.drop_column("documents", "department_id")
