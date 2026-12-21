-- =============================================================================
-- schema.sql — combined DDL for the PostgreSQL master tables (v4. 3-Factor Metric Sync)
-- Idempotency: IF NOT EXISTS — fully safe to run repeatedly (with migrations and detailed metric collection)
-- =============================================================================
CREATE EXTENSION IF NOT EXISTS vector;

-- ── 1. Domain registry (basis for the pipeline DOMAIN_PENDING interlock)
CREATE TABLE IF NOT EXISTS domain_registry (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         TEXT NOT NULL UNIQUE,
    label_ko     TEXT NOT NULL,
    description  TEXT,
    color_hex    TEXT NOT NULL DEFAULT '#6366f1',
    is_active    BOOLEAN NOT NULL DEFAULT true,
    created_at   TIMESTAMPTZ DEFAULT now(),
    created_by   TEXT NOT NULL DEFAULT 'system'
);

-- ── 2.0 Persistent volume migration: rename documents → knowledge_documents (idempotent)
ALTER TABLE IF EXISTS documents RENAME TO knowledge_documents;

-- ── 2. Source document master table
CREATE TABLE IF NOT EXISTS knowledge_documents (
    doc_id            TEXT PRIMARY KEY,
    source_prefix     TEXT NOT NULL,
    original_url      TEXT NOT NULL,
    content_hash      CHAR(8) NOT NULL,
    etag              TEXT,
    doc_lang          TEXT, -- original language of the document
    lang              TEXT, -- programming language
    framework         TEXT, -- framework
    version           TEXT, -- framework version
    infer_confidence  FLOAT,                              -- confidence of the metadata inference
    is_deprecated     BOOLEAN NOT NULL DEFAULT false,     -- document soft delete flag
    state             TEXT NOT NULL DEFAULT 'PENDING',
    created_at        TIMESTAMPTZ DEFAULT now(),
    updated_at        TIMESTAMPTZ,
    CONSTRAINT documents_state_check
        CHECK (state IN ('PENDING','CRAWLING','EXTRACTING','EXTRACTED','COMMITTED','FAILED'))
);

-- ── 2.1 Persistent volume migration: add new columns to the existing knowledge_documents table
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS etag     TEXT;
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS doc_lang TEXT;

-- ── 3. Concept master table (keeps the hybrid vector spec)
CREATE TABLE IF NOT EXISTS concepts (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    concept_name   TEXT NOT NULL UNIQUE,
    doc_id         TEXT REFERENCES knowledge_documents(doc_id) ON DELETE SET NULL,
    domains        TEXT[] NOT NULL,
    concept_type   TEXT,
    cwe_id         TEXT,
    owasp_id       TEXT,                               -- unified spec that owasp_category converged on
    severity       TEXT,
    description_ko TEXT,
    root_cause     TEXT,                               -- root cause of the weakness/defect
    is_deprecated  BOOLEAN NOT NULL DEFAULT false,     -- concept soft delete flag
    aliases        TEXT[] NOT NULL DEFAULT '{}',
    name_vector    vector(1024),                        -- 3-Factor matching vector combining name + synonyms
    desc_vector    vector(1024),                        -- semantic vector of the summary description
    created_at     TIMESTAMPTZ DEFAULT now(),
    updated_at     TIMESTAMPTZ
);

-- ── 4. Staging table (DRAFT ➔ APPROVED ➔ COMMITTED)
-- 🎯 Detailed score columns for tracing back the 3-Factor similarity
CREATE TABLE IF NOT EXISTS staging_concepts (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id          UUID NULL,
    doc_id              TEXT REFERENCES knowledge_documents(doc_id) ON DELETE CASCADE,
    concept_json        JSONB NOT NULL,
    state               TEXT NOT NULL DEFAULT 'DRAFT',
    known_domains       TEXT[] DEFAULT '{}',
    unknown_domains     TEXT[] DEFAULT '{}',
    infer_action        TEXT,                          -- precomputed action (MERGE/RELATED_TO/NEW)
    infer_confidence    FLOAT DEFAULT 0.0,             -- final combined 3-Factor hybrid score (Confidence)
    target_concept_name TEXT,                          -- master concept name targeted by MERGE/RELATED_TO
    score_jaro_winkler  FLOAT DEFAULT 0.0,             -- 1) lexical structure match score (40%)
    score_name_vector   FLOAT DEFAULT 0.0,             -- 2) combined keyword context vector score (30%)
    score_desc_vector   FLOAT DEFAULT 0.0,             -- 3) summary description cosine similarity score (30%)
    reviewed_at         TIMESTAMPTZ,
    committed_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT now()
);
SET maintenance_work_mem = '512MB';
-- ── 5. Pipeline run log (feeds the single-channel SSE stream)
CREATE TABLE IF NOT EXISTS pipeline_logs (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id     TEXT REFERENCES knowledge_documents(doc_id) ON DELETE SET NULL,
    session_id UUID NOT NULL,                          -- unique key identifying the task session
    agent      TEXT NOT NULL,                          -- name of the agent that raised the event
    level      TEXT NOT NULL DEFAULT 'INFO',           -- log level
    message    TEXT,                                   -- live status subText message
    etag              TEXT,
    description              TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_concepts_name_vector_hnsw
ON concepts USING hnsw (name_vector vector_cosine_ops)
WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS idx_concepts_desc_vector_hnsw
ON concepts USING hnsw (desc_vector vector_cosine_ops)
WITH (m = 24, ef_construction = 100);

-- ── Initial domain registry seed
INSERT INTO domain_registry (name, label_ko, description, color_hex) VALUES
    ('security',    '보안',    '보안 취약점 및 방어 메커니즘', '#ef4444'),
    ('performance', '성능',    '성능 안티패턴 및 최적화 기법', '#3b82f6')
ON CONFLICT (name) DO NOTHING;

CREATE TABLE IF NOT EXISTS framework_metadata (
    framework        TEXT PRIMARY KEY,              -- 'NestJS', 'Kubernetes', 'Docker' (Canonical Key)
    url_patterns     TEXT[] NOT NULL,               -- 🎯 [★ added] array of strings for regex matching
    supported_langs  TEXT[] NOT NULL,               -- ['typescript', 'javascript'] array of languages
    default_lang     TEXT NOT NULL,                 -- default language used as the fallback
    created_at       TIMESTAMPTZ DEFAULT now()
);

-- ── 🎯 Seed of regexes for web frameworks and cloud infrastructure
INSERT INTO framework_metadata (framework, url_patterns, supported_langs, default_lang) VALUES
('NestJS',      ARRAY['nestjs\.com', 'docs\.nestjs\.com'],             ARRAY['typescript', 'javascript'], 'typescript'),
('Express',     ARRAY['expressjs\.com'],                               ARRAY['javascript', 'typescript'], 'javascript'),
('Spring',      ARRAY['spring\.io', 'docs\.spring\.io'],               ARRAY['java', 'kotlin'],           'java'),
('Django',      ARRAY['djangoproject\.com'],                           ARRAY['python'],                   'python'),
('FastAPI',     ARRAY['fastapi\.tiangolo\.com'],                       ARRAY['python'],                   'python'),
('ASP.NET Core',ARRAY['microsoft\.com/net', 'learn\.microsoft\.com'],  ARRAY['c#'],                       'c#'),
('Next.js',     ARRAY['nextjs\.org', 'nextjs\.com'],                   ARRAY['typescript', 'javascript'], 'typescript'),
('Gin',         ARRAY['gin-gonic\.com', 'github\.com/gin-gonic'],      ARRAY['go'],                       'go'),
('Docker',      ARRAY['docker\.com', 'docs\.docker\.com', 'dockerfile'],ARRAY['dockerfile'],               'dockerfile'),
('Kubernetes',  ARRAY['kubernetes\.io', 'k8s\.io', 'k8s'],             ARRAY['yaml', 'json'],             'yaml'),
('Terraform',   ARRAY['terraform\.io', 'hashicorp\.com/terraform'],    ARRAY['hcl'],                      'hcl')
ON CONFLICT (framework) DO UPDATE
SET url_patterns = EXCLUDED.url_patterns,
    supported_langs = EXCLUDED.supported_langs,
    default_lang = EXCLUDED.default_lang;

-- =============================================================================
-- ── Migration additions (idempotent — safe to re-run on an existing volume)
-- =============================================================================

-- knowledge_documents: add session_id (prd §1.3 SSE /api/pipeline/stream/{session_id})
ALTER TABLE knowledge_documents ADD COLUMN IF NOT EXISTS session_id TEXT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS idx_knowledge_document_session
    ON knowledge_documents (session_id);

-- staging_concepts: session_id index (idempotent FAILED cleanup — prd ★ bug prevention)
CREATE INDEX IF NOT EXISTS idx_staging_concepts_session
    ON staging_concepts (session_id);

-- staging_concepts: HITL concurrency — partial index for processing APPROVED rows serially
-- (prevents double commits when using SELECT FOR UPDATE SKIP LOCKED, prd ★)
CREATE INDEX IF NOT EXISTS idx_staging_concepts_approved
    ON staging_concepts (id)
    WHERE state = 'APPROVED';

-- staging_concepts: state / infer_action CHECK constraints (idempotent DO-block)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE table_name = 'staging_concepts'
          AND constraint_name = 'staging_concepts_state_check'
    ) THEN
        ALTER TABLE staging_concepts
            ADD CONSTRAINT staging_concepts_state_check
            CHECK (state IN ('DRAFT','APPROVED','REJECTED','COMMITTED'));
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE table_name = 'staging_concepts'
          AND constraint_name = 'staging_concepts_infer_action_check'
    ) THEN
        ALTER TABLE staging_concepts
            ADD CONSTRAINT staging_concepts_infer_action_check
            CHECK (infer_action IN ('NEW','MERGE','RELATED_TO'));
    END IF;
END $$;

-- pipeline_logs: session_id index (for reading the SSE stream)
CREATE INDEX IF NOT EXISTS idx_pipeline_logs_session
    ON pipeline_logs (session_id);

-- ★ Correction reminder (score_metrics 0.0 bug — schema.md ★)
-- A default of 0.0 in the score_* columns means "not calculated yet".
-- hybrid_resolver._resolve() must fill and record the {jaro, name_vec, desc_vec} dict.
-- Moving to state=APPROVED while all 3-Factor scores are 0.0 is not allowed.
-- (a SUM(score_*) > 0 check still needs to be added to the approver service)
