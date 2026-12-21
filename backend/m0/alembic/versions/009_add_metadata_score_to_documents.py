"""add metadata_score to documents

Revision ID: 009
Revises: 008
Create Date: 2026-06-14

documents.metadata_score: Stage 5b metadata validation quality score (0.0~1.0).
Recorded when Stage 6 saves, so per-document metadata quality can be queried directly with SQL.
"""
from alembic import op
import sqlalchemy as sa

revision = "009"
down_revision = "008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("metadata_score", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "metadata_score")
