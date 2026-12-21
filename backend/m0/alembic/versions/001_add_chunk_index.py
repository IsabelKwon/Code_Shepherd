"""add chunk_index to chunks table

Revision ID: 001
Revises:
Create Date: 2026-06-07

chunk_index: integer column that guarantees chunk insertion order within a document.
Fixes the parsing preview order getting shuffled for DOCX/TXT documents
whose page_number is NULL.

Existing chunks: backfilled without reversal using ROW_NUMBER based on ctid.
"""
from alembic import op
import sqlalchemy as sa

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "chunks",
        sa.Column("chunk_index", sa.Integer(), nullable=True),
    )

    # Backfill existing chunks: assign a 0-based index in ctid order within each doc_id group
    op.execute("""
        WITH numbered AS (
            SELECT
                chunk_id,
                ROW_NUMBER() OVER (
                    PARTITION BY doc_id
                    ORDER BY ctid
                ) - 1 AS idx
            FROM chunks
        )
        UPDATE chunks c
        SET chunk_index = n.idx
        FROM numbered n
        WHERE c.chunk_id = n.chunk_id
    """)


def downgrade() -> None:
    op.drop_column("chunks", "chunk_index")
