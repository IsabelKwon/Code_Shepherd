"""Neo4j seed script — fully idempotent MERGE-based initialization.

Run:
    cd backend
    python scripts/seed_neo4j.py

Environment variables:
    NEO4J_URI       bolt://localhost:7688
    NEO4J_USER      neo4j
    NEO4J_PASSWORD  password

Depends on:
    Neo4j APOC plugin (apoc.create.addLabels, apoc.coll.toSet)
.\.venv-win\Scripts\python.exe script\seed_neo4j.py    
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import neo4j

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.adapters.db.neo4j_repo import Neo4jConceptRepo
from app.domain.models import ConceptExtractionSchema

# ── path constants ────────────────────────────────────────────────────────────

SCRIPTS_DIR = Path(__file__).parent
CYPHER_PATH = SCRIPTS_DIR / "init_db.cypher"
SEC_JSON = SCRIPTS_DIR / "seed" / "security" / "security_concepts.json"
PERF_JSON = SCRIPTS_DIR / "seed" / "performance" / "performance_concepts.json"
# SCRIPTS_DIR = Path(__file__).parent
# SEC_JSON = SCRIPTS_DIR / "concept.json"

def _driver() -> neo4j.AsyncDriver:
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7688")
    user = os.getenv("NEO4J_USER", "neo4j")
    pw = os.getenv("NEO4J_PASSWORD", "codeshepherd")
    return neo4j.AsyncGraphDatabase.driver(uri, auth=(user, pw))


async def _seed_batch(
    repo: Neo4jConceptRepo,
    data: list[dict],
    domain_label: str,
) -> int:
    merged = 0
    for raw in data:
        try:
            concept = ConceptExtractionSchema(**raw)
            master = await repo.merge_concept(concept)
            print(f"  [OK] {domain_label} → '{master}'")
            merged += 1
        except Exception as exc:
            name = raw.get("concept_name", "?")
            print(f"  [ERR] {domain_label}/{name}: {exc}")
    return merged


async def main() -> None:
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7688")
    print(f"[seed_neo4j] connecting: {uri}")

    driver = _driver()
    try:
        # On the first docker compose start the neo4j container may not be ready yet, so retry
        for attempt in range(1, 31):
            try:
                await driver.verify_connectivity()
                break
            except Exception as exc:
                print(f"[seed_neo4j] waiting for Neo4j... ({attempt}/30) {exc}")
                await asyncio.sleep(2)
        else:
            raise RuntimeError("Neo4j connection failed - exceeded 30 retries")

        repo = Neo4jConceptRepo(driver)

        # 1. Schema initialization — 8 constraints + indexes
        print("[1/3] Initializing the Neo4j schema...")
        await repo.init_schema(CYPHER_PATH)
        print("  → constraints and indexes applied")
        
        print("[extra] Creating the L1 domain hub nodes (security, performance)...")
        async with driver.session() as session:
            await session.execute_write(
                lambda tx: tx.run("MERGE (:Domain {name: 'security'})")
            )
            await session.execute_write(
                lambda tx: tx.run("MERGE (:Domain {name: 'performance'})")
            )
        print("  → domain hubs created")
        
        # 2. Security domain seed
        print("[2/3] MERGE of security domain Concepts...")
        sec_data: list[dict] = json.loads(SEC_JSON.read_text(encoding="utf-8"))
        n_sec = await _seed_batch(repo, sec_data, "security")
        print(f"  → {n_sec}")

        # 3. Performance domain seed
        print("[3/3] MERGE of performance domain Concepts...")
        perf_data: list[dict] = json.loads(PERF_JSON.read_text(encoding="utf-8"))
        n_perf = await _seed_batch(repo, perf_data, "performance")
        print(f"  → {n_perf}")

        print("[wait] Synchronizing the database commit (0.5 seconds)...")
        await asyncio.sleep(0.5)
        
        # ── ⭕ Change 2: finish the skeleton and cross edges in explicit write transactions ──
        print("[extra] Completing the BELONGS_TO cross edges and skeleton between L1 domains and L2 concepts...")
        async with driver.session() as session:
            query = """
                MATCH (c:Concept), (d:Domain)
                WHERE d.name IN c.domains
                MERGE (c)-[:BELONGS_TO]->(d)
            """
            await session.execute_write(lambda tx: tx.run(query))
            
        print("   → 4-layer ontology dependencies and cross edges fully connected!")

        print(f"\n[done] {n_sec + n_perf} in total — idempotent (safe to run repeatedly)")
    finally:
        await driver.close()


if __name__ == "__main__":
    asyncio.run(main())
