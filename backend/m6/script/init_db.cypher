// =============================================================================
// init_db.cypher — initializes constraints and indexes of the Neo4j 4-layer knowledge graph (final version)
// Idempotency: guaranteed by IF NOT EXISTS — fully safe to run repeatedly (Neo4j 5.x standard syntax)
// =============================================================================

// ── [🔒 Layers 1-3] uniqueness constraints for the core master nodes (Core Constraints) ──

// ① uniqueness constraint on the name field of top-level domain nodes
CREATE CONSTRAINT domain_name_unique IF NOT EXISTS FOR (d:Domain) REQUIRE d.name IS UNIQUE;

// ② uniqueness constraint on the name field of central master concept nodes (the heart of the whole knowledge graph)
CREATE CONSTRAINT concept_name_unique IF NOT EXISTS FOR (c:Concept) REQUIRE c.name IS UNIQUE;

// ③ uniqueness constraint on the name field of mitigation mechanism nodes
// ⚠️ Note: to keep multiple languages/frameworks separate, the backend Graph Writer layer must inject
// a unique name in lowercase snake case combined with an environment suffix.
CREATE CONSTRAINT mechanism_name_unique IF NOT EXISTS FOR (m:Mechanism) REQUIRE m.name IS UNIQUE;

// ⑦ uniqueness constraint for root cause nodes
CREATE CONSTRAINT root_cause_name_unique IF NOT EXISTS FOR (r:RootCause) REQUIRE r.name IS UNIQUE;

// ⑧ uniqueness constraint for affected component nodes
CREATE CONSTRAINT component_name_unique IF NOT EXISTS FOR (x:Component) REQUIRE x.name IS UNIQUE;


// ── [🔒 Layer 4 and leaf assets] uniqueness constraints for the lower layer (Peripheral Constraints) ──

// ④ composite uniqueness constraint for versioned code playbook nodes
// (PRD rule: enforces the 'parentName_language_languageVersion_framework_version' format assembled atomically by the backend)
CREATE CONSTRAINT code_example_unq_id_unique IF NOT EXISTS FOR (ce:CodeExample) REQUIRE ce.unq_id IS UNIQUE;

// ⑤ uniqueness constraint for middleware configuration property nodes
CREATE CONSTRAINT property_unq_key_unique IF NOT EXISTS FOR (p:Property) REQUIRE p.unq_key IS UNIQUE;

// ⑥ uniqueness constraint on the hashed ID of source document master nodes
// (physically enforces the integrity of {PREFIX}_{normalized_URL}_{first_8_of_SHA256})
CREATE CONSTRAINT document_id_unique IF NOT EXISTS FOR (doc:Document) REQUIRE doc.id IS UNIQUE;


// ── [⚡ Index layer] multi-label fast scan and state filter indexes (Performance Indexes) ──

// ① multi-label fast scan index for the security domain (prevents a full scan when opening the security page)
CREATE INDEX security_concept_idx IF NOT EXISTS FOR (c:Security) ON (c.name);

// ② multi-label fast scan index for the performance domain (prevents a full scan when opening the performance page)
CREATE INDEX performance_concept_idx IF NOT EXISTS FOR (c:Performance) ON (c.name);

// ③ index for fast lookup of the life cycle (soft delete) active/inactive state
CREATE INDEX concept_active_status_idx IF NOT EXISTS FOR (c:Concept) ON (c.is_deprecated);

// ④ index for lookups by OWASP category ID
CREATE INDEX concept_owasp_idx IF NOT EXISTS FOR (c:Concept) ON (c.owasp_id);

// ⑤ 🎯 [★ corrected] index syntax for lookups by CWE number
CREATE INDEX concept_cwe_idx IF NOT EXISTS FOR (c:Concept) ON (c.cwe_id);


// ── [⚡ Extra patch for production] playbook filter and synonym full-text indexes ──

// ⑥ index for fast lookup of only the code snippets of a given framework/language in the dashboard inspector panel
CREATE INDEX code_example_lookup_idx IF NOT EXISTS FOR (ce:CodeExample) ON (ce.lang, ce.framework);

// ⑦ 'full-text search index' based on synonyms and Korean translated names, to prevent duplicates at the entrance
// Even if the AI or a human admin searches with a typo or Korean alias instead of the official name, it converges on a single master node.
CREATE FULLTEXT INDEX concept_aliases_fulltext_idx IF NOT EXISTS FOR (c:Concept) ON EACH [c.name, c.aliases];