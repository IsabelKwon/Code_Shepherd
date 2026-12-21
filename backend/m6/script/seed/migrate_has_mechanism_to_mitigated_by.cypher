// migrate_has_mechanism_to_mitigated_by.cypher
// Aligns existing (c:Concept)-[:HAS_MECHANISM]->(m:Mechanism) edges to MITIGATED_BY (docs/schema.md §2.1).
// Idempotent: safe to re-run in an already converted environment (no change if MATCH returns nothing).

MATCH (c:Concept)-[old:HAS_MECHANISM]->(m:Mechanism)
MERGE (c)-[:MITIGATED_BY]->(m)
DELETE old;
