"""
A4 — categories migration completeness test

Verifies that every key in _category_definitions.CATEGORY_DEFINITIONS
is included in the INSERT seeds of the Alembic migration files.

Bug scenario:
    If a category key is added to _category_definitions.py
    but missing from the migration seed, then when lifespan loads the DB
    that category drops out of VALID_CATEGORIES and HITL keeps being triggered.
"""

from __future__ import annotations

import os
import re


def _collect_seeded_category_names() -> set[str]:
    """Collect the category names INSERTed across all Alembic migration files."""
    migrations_dir = os.path.join(
        os.path.dirname(__file__), "..", "alembic", "versions"
    )
    seeded: set[str] = set()
    for filename in sorted(os.listdir(migrations_dir)):
        if not filename.endswith(".py"):
            continue
        filepath = os.path.join(migrations_dir, filename)
        with open(filepath, encoding="utf-8") as f:
            content = f.read()
        # Extract INSERT VALUES entries of the form ('category name', 'description')
        matches = re.findall(r"\('([^']+)',\s*'[^']*'\)", content)
        seeded.update(matches)
    return seeded


def test_all_pipeline_categories_seeded_in_migrations():
    """
    Every pipeline category key must exist in the Alembic migration seeds.

    RED for now because AI_ML, 프로젝트관리 and 코드성능검증 are missing.
    """
    from app.pipeline._category_definitions import CATEGORY_DEFINITIONS

    pipeline_keys = set(CATEGORY_DEFINITIONS.keys())
    seeded_names = _collect_seeded_category_names()

    missing = pipeline_keys - seeded_names
    assert not missing, (
        f"{len(missing)} categories missing from the migration seed: {missing}\n"
        "→ add an INSERT seed to a new Alembic migration."
    )


def test_seeded_categories_not_empty():
    """At least 1 category must be extracted from the migration files."""
    seeded = _collect_seeded_category_names()
    assert len(seeded) >= 6, f"too few seeded categories: {seeded}"
