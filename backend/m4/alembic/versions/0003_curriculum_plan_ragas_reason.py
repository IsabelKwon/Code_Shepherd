"""Add the ragas_reason column to curriculum_plan (T12 — records why the RAGAS evaluation failed, D14)

Records the failure reason of the last attempt when the RAGAS evaluation did not pass.
"low_faithfulness" | "low_relevancy" | null (passed, or RAGAS not run)

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-11
"""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("curriculum_plan", sa.Column("ragas_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("curriculum_plan", "ragas_reason")
