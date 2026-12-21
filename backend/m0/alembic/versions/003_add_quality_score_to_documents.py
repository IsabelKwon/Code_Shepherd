"""add quality_score to documents

Revision ID: 003
Revises: 002
Create Date: 2026-06-09

documents.quality_score: Stage 2 markdown validation quality score (0.0~1.0).
Also saved on the success path so the /kms/docs/{id}/details API can return it.
"""
from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("quality_score", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "quality_score")
