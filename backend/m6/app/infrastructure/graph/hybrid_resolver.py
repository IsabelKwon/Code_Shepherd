"""Hybrid 3-Factor similarity Resolver — JaroWinkler + cosine vectors."""

from __future__ import annotations

import hashlib
import math
import random
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

import asyncpg
import jellyfish

from app.core.config import USE_REAL_LLM, pg_dsn
from app.infrastructure.embeddings import get_client

MERGE_THRESHOLD = 0.88
RELATED_THRESHOLD = 0.72
NAME_VECTOR_THRESHOLD = 0.8
DESC_VECTOR_THRESHOLD = 0.8


class ResolveAction(str, Enum):
    MERGE = "MERGE"
    RELATED_TO = "RELATED_TO"
    NEW = "NEW"


@dataclass
class ResolveResult:
    action: ResolveAction
    score: float
    target_concept_name: Optional[str]
    score_jaro_winkler: float
    score_name_vector: float
    score_desc_vector: float


class HybridResolver:
    """Decides graph MERGE/RELATED_TO/NEW based on 3-Factor similarity."""

    def __init__(self, dsn: Optional[str] = None) -> None:
        self._dsn = dsn or pg_dsn()

    async def resolve(
        self,
        name: str,
        aliases: list[str],
        name_vector: list[float],
        desc_vector: Optional[list[float]],
    ) -> ResolveResult:
        """Compares with the PG concepts table and decides by the highest score."""
        conn = await asyncpg.connect(self._dsn)
        try:
            candidates = await conn.fetch(
                """
                SELECT concept_name, aliases,
                       name_vector::text, desc_vector::text
                FROM concepts
                WHERE is_deprecated = false
                """
            )
        finally:
            await conn.close()

        incoming_names = _normalize_name_set([name] + aliases)

        best = ResolveResult(
            action=ResolveAction.NEW,
            score=0.0,
            target_concept_name=None,
            score_jaro_winkler=0.0,
            score_name_vector=0.0,
            score_desc_vector=0.0,
        )

        for row in candidates:
            existing_name: str = row["concept_name"]
            existing_aliases: list[str] = list(row["aliases"] or [])

            # [Track A - step 1] exact 1:1 text match (compared after normalization)
            if _normalize_name(name) == _normalize_name(existing_name):
                return ResolveResult(
                    action=ResolveAction.MERGE,
                    score=1.0,
                    target_concept_name=existing_name,
                    score_jaro_winkler=1.0,
                    score_name_vector=1.0,
                    score_desc_vector=1.0,
                )

            # [Track A - step 2] alias list lookup (intersection after normalizing both sides)
            existing_names = _normalize_name_set([existing_name] + existing_aliases)
            if incoming_names & existing_names:
                return ResolveResult(
                    action=ResolveAction.MERGE,
                    score=1.0,
                    target_concept_name=existing_name,
                    score_jaro_winkler=1.0,
                    score_name_vector=1.0,
                    score_desc_vector=1.0,
                )

            jw = _jaro_winkler_max(name, aliases, existing_name, existing_aliases)

            existing_nv = _parse_pg_vector(row["name_vector"])
            cos_name = (
                _cosine(name_vector, existing_nv)
                if existing_nv and name_vector
                else 0.0
            )

            existing_dv = _parse_pg_vector(row["desc_vector"])
            cos_desc = (
                _cosine(desc_vector, existing_dv)
                if existing_dv and desc_vector
                else 0.0
            )

            score = jw * 0.4 + cos_name * 0.3 + cos_desc * 0.3

            # [Track B] no exact match + name_vector/desc_vector similarity both >= 0.8 → MERGE confirmed
            if cos_name >= NAME_VECTOR_THRESHOLD and cos_desc >= DESC_VECTOR_THRESHOLD:
                action = ResolveAction.MERGE
                score = max(score, MERGE_THRESHOLD)
            else:
                # If neither track A nor B is met, it is never raised to MERGE (only RELATED_TO/NEW are possible)
                action = ResolveAction.RELATED_TO if score >= RELATED_THRESHOLD else ResolveAction.NEW

            if _candidate_rank(action, score) > _candidate_rank(best.action, best.score):
                best = ResolveResult(
                    action=action,
                    score=score,
                    target_concept_name=existing_name,
                    score_jaro_winkler=jw,
                    score_name_vector=cos_name,
                    score_desc_vector=cos_desc,
                )

        return best

    async def do_centroid_shift(
        self,
        concept_name: str,
        new_aliases: list[str],
        new_description_ko: Optional[str] = None,
    ) -> None:
        """After MERGE is confirmed, re-embeds the alias pool → UPDATEs PG name_vector.

        If new_description_ko is given, desc_vector is re-indexed too
        (extract_advanced.md §4C vector store synchronization).

        Centroid Shifting: if re-embedding fails, the transaction rolls back so PG/Neo4j aliases do not diverge.
        """
        conn = await asyncpg.connect(self._dsn)
        try:
            row = await conn.fetchrow(
                "SELECT aliases FROM concepts WHERE concept_name = $1", concept_name
            )
            if row is None:
                return
            existing: list[str] = list(row["aliases"] or [])
            merged_pool = list(dict.fromkeys([concept_name] + existing + new_aliases))
            corpus = " ".join(merged_pool)

            name_vec = await _embed_async(corpus)
            if name_vec is None:
                raise RuntimeError(f"Centroid Shifting re-embedding failed: {concept_name}")
            name_vec_str = "[" + ",".join(f"{v:.6f}" for v in name_vec) + "]"

            desc_vec_str: Optional[str] = None
            if new_description_ko:
                desc_vec = await _embed_async(new_description_ko)
                if desc_vec is None:
                    raise RuntimeError(f"desc_vector re-embedding failed: {concept_name}")
                desc_vec_str = "[" + ",".join(f"{v:.6f}" for v in desc_vec) + "]"

            async with conn.transaction():
                if desc_vec_str is not None:
                    await conn.execute(
                        """
                        UPDATE concepts
                        SET name_vector = $1::vector, aliases = $2,
                            desc_vector = $3::vector, description_ko = $4,
                            updated_at = now()
                        WHERE concept_name = $5
                        """,
                        name_vec_str,
                        merged_pool,
                        desc_vec_str,
                        new_description_ko,
                        concept_name,
                    )
                else:
                    await conn.execute(
                        """
                        UPDATE concepts
                        SET name_vector = $1::vector, aliases = $2, updated_at = now()
                        WHERE concept_name = $3
                        """,
                        name_vec_str,
                        merged_pool,
                        concept_name,
                    )
        finally:
            await conn.close()


# ── utilities ──────────────────────────────────────────────────────────────────

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_name(s: str) -> str:
    """Lowercases + removes all whitespace (normalization for the step 1 exact match)."""
    return _WHITESPACE_RE.sub("", s.lower())


def _normalize_name_set(names: list[str]) -> set[str]:
    """Normalizes a list of names/aliases into a set (for the step 2 alias intersection)."""
    return {_normalize_name(n) for n in names}


def _candidate_rank(action: "ResolveAction", score: float) -> tuple[int, float]:
    """Candidate priority — MERGE (Track B) > RELATED_TO > NEW; compared by score within the same level."""
    priority = {ResolveAction.MERGE: 2, ResolveAction.RELATED_TO: 1, ResolveAction.NEW: 0}
    return (priority[action], score)


def _jaro_winkler_max(
    name: str,
    aliases: list[str],
    existing_name: str,
    existing_aliases: list[str],
) -> float:
    """Highest JaroWinkler score — case-insensitive, compares every alias 1:1."""
    pool_a = [name.lower().replace(" ", "")] + [a.lower().replace(" ", "") for a in aliases]
    pool_b = [existing_name.lower().replace(" ", "")] + [a.lower().replace(" ", "") for a in existing_aliases]
    best = 0.0
    for a in pool_a:
        for b in pool_b:
            s = jellyfish.jaro_winkler_similarity(a, b)
            if s > best:
                best = s
    return best


def _cosine(v1: list[float], v2: list[float]) -> float:
    """Cosine similarity based on the dot product of L2-normalized vectors."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    mag1 = math.sqrt(sum(a * a for a in v1))
    mag2 = math.sqrt(sum(b * b for b in v2))
    if mag1 == 0.0 or mag2 == 0.0:
        return 0.0
    return dot / (mag1 * mag2)


def _parse_pg_vector(text: Optional[str]) -> Optional[list[float]]:
    """PG vector text '[0.1,0.2,...]' → list[float]."""
    if not text:
        return None
    try:
        return [float(x) for x in text.strip("[]").split(",")]
    except (ValueError, AttributeError):
        return None


def _action_from_score(score: float) -> ResolveAction:
    if score >= MERGE_THRESHOLD:
        return ResolveAction.MERGE
    if score >= RELATED_THRESHOLD:
        return ResolveAction.RELATED_TO
    return ResolveAction.NEW


EMBEDDING_DIM = 1024


def _mock_embed_vector(text: str) -> list[float]:
    """Returns a deterministic mock vector when USE_MOCK_LLM=true."""
    seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16) % (2**32)
    rng = random.Random(seed)
    vec = [rng.uniform(-1.0, 1.0) for _ in range(EMBEDDING_DIM)]
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec]


async def _embed_async(text: str) -> Optional[list[float]]:
    """Embeds with the local bge-m3. Returns a deterministic mock vector if USE_MOCK_LLM=true."""
    if not USE_REAL_LLM:
        return _mock_embed_vector(text)
    return get_client().embed(text)
