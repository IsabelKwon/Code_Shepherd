"""Add the curator_instruction/attempt_count columns to curriculum_plan (T16, D22)

Records the last instruction the Curator Agent used to generate the card (curator_instruction)
and the number of build_card attempts (attempt_count, including D26 retries).

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-13
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("curriculum_plan", sa.Column("curator_instruction", JSONB(), nullable=True))
    op.add_column(
        "curriculum_plan",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("curriculum_plan", "attempt_count")
    op.drop_column("curriculum_plan", "curator_instruction")
