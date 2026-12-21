"""categories DB module — SQLAlchemy async version.

Dynamically queries and adds to the category list in the categories table.
Replaces the VALID_CATEGORIES code constant to allow runtime extension.

Table schema (migrations/004_add_categories_table.sql):
    CREATE TABLE categories (
        id          SERIAL PRIMARY KEY,
        name        VARCHAR(100) NOT NULL UNIQUE,
        description TEXT         NOT NULL DEFAULT '',
        active      BOOLEAN      NOT NULL DEFAULT TRUE,
        created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
    );
"""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)


async def get_categories(session_factory: async_sessionmaker[AsyncSession]) -> list[str]:
    """Return the list of active category names."""
    async with session_factory() as session:
        result = await session.execute(
            text("SELECT name FROM categories WHERE active = TRUE ORDER BY name")
        )
        rows = result.fetchall()
    return [row[0] for row in rows]


async def get_valid_categories(session_factory: async_sessionmaker[AsyncSession]) -> frozenset[str]:
    """Return active categories as a frozenset (for the stage5b rule-check)."""
    names = await get_categories(session_factory)
    return frozenset(names)


async def add_category(
    session_factory: async_sessionmaker[AsyncSession],
    name: str,
    description: str = "",
) -> None:
    """Add a new category. Ignored if it already exists (ON CONFLICT DO NOTHING)."""
    async with session_factory() as session:
        await session.execute(
            text("""
                INSERT INTO categories (name, description)
                VALUES (:name, :description)
                ON CONFLICT (name) DO NOTHING
            """),
            {"name": name.strip(), "description": description.strip()},
        )
        await session.commit()
    logger.info(f"Category added/checked: '{name}'")
