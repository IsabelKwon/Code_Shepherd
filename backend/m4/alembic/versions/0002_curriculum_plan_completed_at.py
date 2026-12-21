"""Add the completed_at column to curriculum_plan (POST /api/complete, D11)

Separate from status='completed' (whether card generation succeeded), this column
records when the user actually finished studying the card.

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-07
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import TIMESTAMP

TZ = TIMESTAMP(timezone=True)

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("curriculum_plan", sa.Column("completed_at", TZ, nullable=True))


def downgrade() -> None:
    op.drop_column("curriculum_plan", "completed_at")
