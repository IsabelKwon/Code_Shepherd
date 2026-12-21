"""add error_message column to documents

Revision ID: 008
Revises: 007
Create Date: 2026-06-13

Saves the error message directly in the documents table when a pipeline exception occurs.
With the old approach (tracing back through agent_traces), the cause was unknown if it crashed before the first trace was written.
"""

from alembic import op
import sqlalchemy as sa

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("error_message", sa.Text, nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "error_message")
