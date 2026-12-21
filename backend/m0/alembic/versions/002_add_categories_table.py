"""add categories table for KB Evolution

Revision ID: 002
Revises: 001
Create Date: 2026-06-08

categories: table for dynamically adding/querying categories in KB Evolution.
Extends the hardcoded frozenset in _category_definitions.py to be DB-backed.
"""
from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    # Insert the existing hardcoded categories as initial data
    op.execute("""
        INSERT INTO categories (name, description) VALUES
        ('코딩컨벤션', '코딩 스타일, 네이밍 규칙, 코드 품질 가이드, 개발 표준'),
        ('아키텍처',   'SW 설계, 시스템 구조, 아키텍처 패턴, API 설계, 데이터 모델링'),
        ('온보딩',     '신입 교육, 입문 가이드, 개발 환경 설정, 팀 규칙 안내'),
        ('보안',       '보안 취약점, 인증·인가, 데이터 보호, 보안 정책'),
        ('배포',       'CI/CD, 배포 프로세스, Docker, Kubernetes, 인프라 운영'),
        ('기타',       '위 카테고리에 명확히 해당하지 않는 경우에만 선택')
        ON CONFLICT (name) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_table("categories")
