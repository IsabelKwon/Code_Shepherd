-- =============================================================================
-- [Organizational Knowledge Management + Developer Onboarding Multi-Agent Platform] Combined DDL
-- Target: PostgreSQL 15+ / pgvector 0.5+
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 0. Extensions
-- -----------------------------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";  -- for gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS vector;        -- for pgVector embedding search


-- =============================================================================
-- 1. users — unified user (new hire/senior) profiles (merges the former developers table)
-- =============================================================================
CREATE TABLE users (
    user_id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    github_id            VARCHAR(100) UNIQUE,
    name                 VARCHAR(100) NOT NULL,
    email                VARCHAR(255) UNIQUE,
    github_url           VARCHAR(500),
    role                 VARCHAR(100) CHECK (role IN ('backend', 'frontend', 'devops', 'fullstack')),
    team                 VARCHAR(100),
    skill_level          VARCHAR(20)  NOT NULL DEFAULT 'junior'
                         CHECK (skill_level IN ('beginner', 'junior', 'mid', 'senior')),
    career_years         INT          NOT NULL DEFAULT 0,
    tech_stack           JSONB        NOT NULL DEFAULT '[]',
    diagnosis_source     VARCHAR(20)  NOT NULL DEFAULT 'form'
                         CHECK (diagnosis_source IN ('github', 'form', 'github+form')),
    diagnosis_confidence FLOAT        NOT NULL DEFAULT 0.0
                         CHECK (diagnosis_confidence BETWEEN 0.0 AND 1.0),
    current_week         INTEGER      DEFAULT 1 CHECK (current_week >= 1),
    joined_at            TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE users IS 'Unified profiles and diagnosis results of all users (new hires, seniors) registered in the system.';
COMMENT ON COLUMN users.user_id              IS 'Unique user identifier (PK)';
COMMENT ON COLUMN users.github_id            IS 'GitHub username. Identifier when receiving webhooks';
COMMENT ON COLUMN users.name                 IS 'Display name';
COMMENT ON COLUMN users.email                IS 'Email — used for login and Slack notifications';
COMMENT ON COLUMN users.github_url           IS 'GitHub repo URL — what the agent diagnoses';
COMMENT ON COLUMN users.role                 IS 'Job role (backend, frontend, etc.)';
COMMENT ON COLUMN users.team                 IS 'Team name (for detecting team changes)';
COMMENT ON COLUMN users.skill_level          IS 'Diagnosed/assigned skill level (beginner~senior)';
COMMENT ON COLUMN users.career_years         IS 'Total years of experience';
COMMENT ON COLUMN users.tech_stack           IS 'Known tech stack (JSON array)';
COMMENT ON COLUMN users.diagnosis_source     IS 'Basis of the diagnosis (github, form, etc.)';
COMMENT ON COLUMN users.diagnosis_confidence IS 'Diagnosis confidence (0.0~1.0)';
COMMENT ON COLUMN users.current_week         IS 'Current onboarding week';
COMMENT ON COLUMN users.joined_at            IS 'Date and time of joining and system registration';

CREATE INDEX idx_users_skill_level ON users (skill_level);
CREATE INDEX idx_users_team        ON users (team);


-- =============================================================================
-- 2. user_skills — extracted skills
-- =============================================================================
CREATE TABLE user_skills (
    id             UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    skill_name     VARCHAR(100) NOT NULL,
    skill_type     VARCHAR(50)  NOT NULL DEFAULT 'framework'
                   CHECK (skill_type IN ('language', 'framework', 'tool', 'concept')),
    proficiency    VARCHAR(20)  NOT NULL DEFAULT 'beginner'
                   CHECK (proficiency IN ('beginner', 'intermediate', 'advanced')),
    extracted_from VARCHAR(20)  NOT NULL DEFAULT 'github'
                   CHECK (extracted_from IN ('github', 'form', 'llm')),
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE user_skills IS 'List of user skills extracted from code analysis or the onboarding form.';
COMMENT ON COLUMN user_skills.user_id IS 'FK referencing the users table';
CREATE INDEX idx_user_skills_user ON user_skills (user_id);


-- =============================================================================
-- 3. documents — metadata of original documents
-- =============================================================================
CREATE TABLE documents (
    doc_id        UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    title         VARCHAR(500) NOT NULL,
    source        VARCHAR(50)  NOT NULL
                  CHECK (source IN ('notion', 'confluence', 'upload', 'slack')),
    source_url    TEXT,
    author        TEXT,
    team          TEXT,
    category      VARCHAR(100)
                  CHECK (category IN ('코딩컨벤션', '아키텍처', '온보딩', '보안', '배포', '기타')),
    file_type     VARCHAR(20)
                  CHECK (file_type IN ('pdf', 'docx', 'pptx', 'md', 'txt')),
    file_path     TEXT,
    last_updated  TIMESTAMPTZ,
    upload_status VARCHAR(20)  NOT NULL DEFAULT 'processing'
                  CHECK (upload_status IN ('processing', 'validated', 'stored', 'failed')),
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE documents IS 'Metadata of uploaded/collected original internal documents.';
COMMENT ON COLUMN documents.doc_id IS 'Common document key (referenced by chunks, etc.)';

CREATE INDEX idx_documents_category ON documents (category);


-- =============================================================================
-- 4. chunks — chunk metadata
-- =============================================================================
CREATE TABLE chunks (
    chunk_id        UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id          UUID         NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    parent_chunk_id UUID         REFERENCES chunks (chunk_id) ON DELETE SET NULL,
    chunk_type      VARCHAR(10)  NOT NULL CHECK (chunk_type IN ('parent', 'child')),
    content         TEXT         NOT NULL,
    token_count     INTEGER      CHECK (token_count > 0),
    page_number     INTEGER      CHECK (page_number > 0),
    section_header  VARCHAR(500),
    storage_path    TEXT,
    vector_id       TEXT,
    trace_id        VARCHAR(30),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE chunks IS 'Chunk data: documents split for search (parent) and precise matching (child).';
CREATE INDEX idx_chunks_doc_id ON chunks (doc_id);


-- =============================================================================
-- 5. chunk_embeddings — embedding vector store
-- =============================================================================
CREATE TABLE chunk_embeddings (
    chunk_id   UUID         PRIMARY KEY REFERENCES chunks (chunk_id) ON DELETE CASCADE,
    embedding  vector(2000),  -- 🌟 team decision: 2000 dimensions everywhere because of a GCP limit
    model_name VARCHAR(100) NOT NULL,
    content    TEXT         NOT NULL,
    metadata   JSONB        NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE chunk_embeddings IS 'Embedding store using pgVector (dimension: 2000).';
CREATE INDEX idx_chunk_embeddings_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops);
CREATE INDEX idx_chunk_embeddings_metadata ON chunk_embeddings USING gin (metadata);


-- =============================================================================
-- 6. kms_documents — refined/approved internal knowledge (KMS)
-- =============================================================================
CREATE TABLE kms_documents (
    id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    title           VARCHAR(300) NOT NULL,
    category        VARCHAR(100),
    content         TEXT         NOT NULL,
    author_id       UUID         REFERENCES users (user_id) ON DELETE SET NULL,
    status          VARCHAR(20)  NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'approved', 'deprecated')),
    objection_rate  FLOAT        NOT NULL DEFAULT 0.0
                    CHECK (objection_rate BETWEEN 0.0 AND 1.0),
    embedding       VECTOR(2000), -- 🌟 team decision: unified dimension
    last_updated_at TIMESTAMPTZ  NOT NULL DEFAULT now(),
    reviewed_at     TIMESTAMPTZ,
    reviewed_by     UUID         REFERENCES users (user_id) ON DELETE SET NULL
);

COMMENT ON TABLE kms_documents IS 'Documents in the official internal knowledge store, reviewed/approved by seniors.';


-- =============================================================================
-- 7. topics — curriculum topic master
-- =============================================================================
CREATE TABLE topics (
    id                  UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    name                VARCHAR(200)  NOT NULL,
    category            VARCHAR(100)  NOT NULL,
    difficulty          VARCHAR(20)   NOT NULL
                        CHECK (difficulty IN ('beginner', 'junior', 'mid', 'senior')),
    estimated_days      INT           NOT NULL DEFAULT 1 CHECK (estimated_days > 0),
    prerequisite_ids    UUID[]        NOT NULL DEFAULT '{}',
    target_levels       VARCHAR(20)[] NOT NULL DEFAULT '{}',
    is_company_specific BOOLEAN       NOT NULL DEFAULT false,
    neo4j_id            VARCHAR(100),
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT now()
);

COMMENT ON TABLE topics IS 'Master data of the learning topics that make up a curriculum.';


-- =============================================================================
-- 8. curriculums — header of a personal curriculum
-- =============================================================================
CREATE TABLE curriculums (
    id           UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    status       VARCHAR(20)  NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'completed', 'paused')),
    total_weeks  INT          NOT NULL CHECK (total_weeks BETWEEN 1 AND 8),
    current_week INT          NOT NULL DEFAULT 1,
    generated_by VARCHAR(20)  NOT NULL DEFAULT 'agent'
                 CHECK (generated_by IN ('agent', 'manual', 'template')),
    started_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT uq_curriculums_active UNIQUE (user_id, status)
);

COMMENT ON TABLE curriculums IS 'Header of each developer''s active onboarding curriculum (max 1 active per user).';


-- =============================================================================
-- 9. curriculum_weeks — learning history by week
-- =============================================================================
CREATE TABLE curriculum_weeks (
    id                   UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    curriculum_id        UUID         NOT NULL REFERENCES curriculums (id) ON DELETE CASCADE,
    week_number          INT          NOT NULL CHECK (week_number > 0),
    focus_area           VARCHAR(200),
    status               VARCHAR(20)  NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'in_progress', 'completed', 'retrying')),
    coverage_avg         FLOAT        NOT NULL DEFAULT 0.0 CHECK (coverage_avg BETWEEN 0.0 AND 1.0),
    critical_issue_count INT          NOT NULL DEFAULT 0,
    rework_count         INT          NOT NULL DEFAULT 0,
    repeat_issue_count   INT          NOT NULL DEFAULT 0,
    retry_count          INT          NOT NULL DEFAULT 0 CHECK (retry_count <= 3),
    topic_sequence       JSONB        NOT NULL DEFAULT '[]',
    skipped_topic_ids    UUID[]       NOT NULL DEFAULT '{}',
    started_at           TIMESTAMPTZ,
    completed_at         TIMESTAMPTZ,
    CONSTRAINT uq_curriculum_weeks UNIQUE (curriculum_id, week_number)
);

COMMENT ON TABLE curriculum_weeks IS 'Weekly learning plan and metrics for the promotion decision (coverage, issue counts).';


-- =============================================================================
-- 10. learning_materials — learning material
-- =============================================================================
CREATE TABLE learning_materials (
    id                UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    week_id           UUID         NOT NULL REFERENCES curriculum_weeks (id) ON DELETE CASCADE,
    topic_id          UUID         REFERENCES topics (id) ON DELETE SET NULL,
    title             VARCHAR(300) NOT NULL,
    source_type       VARCHAR(20)  NOT NULL
                      CHECK (source_type IN ('kms', 'external', 'llm')),
    url               TEXT,
    content           TEXT,
    is_verified       BOOLEAN      NOT NULL DEFAULT false,
    is_active         BOOLEAN      NOT NULL DEFAULT true,
    objection_count   INT          NOT NULL DEFAULT 0,
    embedding         VECTOR(2000), -- 🌟 team decision: unified dimension
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE learning_materials IS 'Mapping and body of learning material assigned to curriculum weeks.';


-- =============================================================================
-- 11. pull_requests — PR metadata
-- =============================================================================
CREATE TABLE pull_requests (
    id               UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    week_id          UUID         REFERENCES curriculum_weeks (id) ON DELETE SET NULL,
    github_pr_url    TEXT,
    github_pr_number INT          NOT NULL,
    status           VARCHAR(20)  NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'closed', 'merged')),
    coverage         FLOAT        NOT NULL DEFAULT 0.0,
    is_lgtm          BOOLEAN      NOT NULL DEFAULT false,
    submitted_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE pull_requests IS 'Metadata of PR requests collected from GitHub webhooks.';

-- api-core Alembic 0005: webhook upsert key (ADD COLUMN when GCP has the table but not the column)
-- ALTER TABLE pull_requests ADD COLUMN repository_full_name VARCHAR(255) NOT NULL;
-- CREATE UNIQUE INDEX uq_pull_requests_repo_number ON pull_requests (repository_full_name, github_pr_number);


-- =============================================================================
-- 12. scan_executions — run records of the combined PR analysis scan
-- =============================================================================
CREATE TABLE scan_executions (
    id           BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id      TEXT         NOT NULL,
    pr_id        TEXT         NOT NULL,
    user_id      UUID         NOT NULL REFERENCES users (user_id),
    scanned_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    execution_ms INT
);

COMMENT ON TABLE scan_executions IS 'Record of one run in which the 4 verification engines (static analysis, security, tests, performance) scanned PR code.';
CREATE INDEX idx_scan_executions_scanned_at ON scan_executions USING brin (scanned_at);


-- =============================================================================
-- 13. scan_issues — individual verification issues
-- =============================================================================
CREATE TABLE scan_issues (
    id             BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scan_id        BIGINT       NOT NULL REFERENCES scan_executions(id) ON DELETE CASCADE,
    agent          TEXT         NOT NULL
                   CHECK (agent IN ('static_analysis','security_scan','test_verification','performance')),
    severity       TEXT         NOT NULL
                   CHECK (severity IN ('Critical','Major','Minor')),
    rule_id        TEXT         NOT NULL,
    file           TEXT,
    line           INT,
    message        TEXT,
    suggestion     TEXT,
    similar_issues JSONB        NOT NULL DEFAULT '[]'
);

COMMENT ON TABLE scan_issues IS 'Individual errors and warnings found in one scan run.';
CREATE INDEX idx_scan_issues_scan_id ON scan_issues (scan_id);


-- =============================================================================
-- 14. pr_reviews — overall verdicts by the agent
-- =============================================================================
CREATE TABLE pr_reviews (
    review_id      UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_id          TEXT         NOT NULL,
    user_id        UUID         NOT NULL REFERENCES users (user_id) ON DELETE RESTRICT,
    task_id        UUID,
    verdict        VARCHAR(20)  CHECK (verdict IN ('lgtm', 'rework', 'escalate')),
    critical_count INTEGER      NOT NULL DEFAULT 0,
    major_count    INTEGER      NOT NULL DEFAULT 0,
    minor_count    INTEGER      NOT NULL DEFAULT 0,
    issues         JSONB        NOT NULL DEFAULT '[]',
    retry_count    INTEGER      NOT NULL DEFAULT 0,
    reviewed_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE pr_reviews IS 'History of final verdicts (LGTM/Rework, etc.) the agent made by combining several scan results.';


-- =============================================================================
-- 15. mistake_patterns — registry for detecting repeated mistakes
-- =============================================================================
CREATE TABLE mistake_patterns (
    pattern_id   UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    pattern_type TEXT         NOT NULL,
    occurrence   INTEGER      NOT NULL DEFAULT 1 CHECK (occurrence >= 1),
    first_seen   DATE         NOT NULL DEFAULT CURRENT_DATE,
    last_seen    DATE         NOT NULL DEFAULT CURRENT_DATE,
    resolved     BOOLEAN      NOT NULL DEFAULT FALSE,
    resolved_at  TIMESTAMPTZ
);

COMMENT ON TABLE mistake_patterns IS 'Accumulates and tracks problem patterns a given user keeps getting wrong.';
CREATE UNIQUE INDEX idx_mistake_patterns_user_pattern ON mistake_patterns (user_id, pattern_type);


-- =============================================================================
-- 16. agent_traces — agent run log (supplements LangSmith)
-- =============================================================================
CREATE TABLE agent_traces (
    trace_id      TEXT         NOT NULL,
    task_id       UUID,
    agent_name    TEXT         NOT NULL,
    doc_id        UUID         REFERENCES documents (doc_id) ON DELETE SET NULL,
    status        TEXT         NOT NULL CHECK (status IN ('success', 'fail', 'review')),
    started_at    TIMESTAMPTZ,
    ended_at      TIMESTAMPTZ,
    execution_ms  INTEGER      CHECK (execution_ms >= 0),
    error_message TEXT,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_agent_traces PRIMARY KEY (trace_id, task_id) DEFERRABLE INITIALLY DEFERRED
);

COMMENT ON TABLE agent_traces IS 'Start-to-end trace log of individual node/workflow runs of the LangGraph agents.';


-- =============================================================================
-- 17. objections — objections to learning material
-- =============================================================================
CREATE TABLE objections (
    id                UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id           UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    material_id       UUID         NOT NULL REFERENCES learning_materials (id) ON DELETE CASCADE,
    objection_type    VARCHAR(20)  NOT NULL CHECK (objection_type IN ('wrong', 'too_easy', 'too_hard')),
    description       TEXT,
    resolution_status VARCHAR(20)  NOT NULL DEFAULT 'pending'
                      CHECK (resolution_status IN ('pending', 'resolved', 'dismissed')),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
    resolved_at       TIMESTAMPTZ
);

COMMENT ON TABLE objections IS 'Objections raised by developers about learning material or difficulty.';


-- =============================================================================
-- 18. senior_approvals — Human-in-the-Loop approvals
-- =============================================================================
CREATE TABLE senior_approvals (
    id            UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    curriculum_id UUID         REFERENCES curriculums (id) ON DELETE SET NULL,
    approval_type VARCHAR(50)  NOT NULL
                  CHECK (approval_type IN ('early_promotion', 'critical_repeat', 'curriculum_redesign')),
    status        VARCHAR(20)  NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'approved', 'rejected')),
    approver_id   UUID         REFERENCES users (user_id),
    note          TEXT,
    requested_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    resolved_at   TIMESTAMPTZ
);

COMMENT ON TABLE senior_approvals IS 'Records senior approval for serious situations the agent cannot judge on its own.';


-- =============================================================================
-- 19. slack_notifications — notification queue
-- =============================================================================
CREATE TABLE slack_notifications (
    id           UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    event_type   VARCHAR(50)  NOT NULL,
    message      TEXT         NOT NULL,
    is_sent      BOOLEAN      NOT NULL DEFAULT false,
    retry_count  INT          NOT NULL DEFAULT 0,
    sent_at      TIMESTAMPTZ,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMENT ON TABLE slack_notifications IS 'Stores messages waiting to be sent to Slack, for asynchronous queuing.';


-- =============================================================================
-- 20. Basic triggers and views (updated_at trigger kept as an example)
-- =============================================================================
CREATE OR REPLACE FUNCTION fn_set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION fn_set_updated_at IS 'Trigger function that sets the updated_at column to the current time on UPDATE';

-- Apply the trigger (main tables)
CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();

CREATE TRIGGER trg_learning_materials_updated_at
    BEFORE UPDATE ON learning_materials
    FOR EACH ROW EXECUTE FUNCTION fn_set_updated_at();


-- =============================================================================
-- Appendix A. teams / team_members (additive in the production DB — api-core Alembic 0004)
-- =============================================================================
-- Synced with the existing users.team (team name string). The team role is team_role (separate from the job role in users.role).

CREATE TABLE IF NOT EXISTS teams (
    team_id               UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    name                  VARCHAR(100) NOT NULL UNIQUE,
    github_repo_full_name VARCHAR(255) NOT NULL UNIQUE,
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS team_members (
    id         UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    team_id    UUID         NOT NULL REFERENCES teams (team_id) ON DELETE CASCADE,
    user_id    UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    team_role  VARCHAR(20)  NOT NULL DEFAULT 'member'
               CHECK (team_role IN ('lead', 'member')),
    joined_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_team_members_team_user UNIQUE (team_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_teams_repo ON teams (github_repo_full_name);
CREATE INDEX IF NOT EXISTS idx_team_members_user ON team_members (user_id);


-- =============================================================================
-- Appendix B. team_invitations (additive in the production DB — api-core Alembic 0006)
-- =============================================================================

CREATE TABLE IF NOT EXISTS team_invitations (
    id                  UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    team_id             UUID         NOT NULL REFERENCES teams (team_id) ON DELETE CASCADE,
    invitee_user_id     UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    invited_by_user_id  UUID         NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    status              VARCHAR(20)  NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'accepted', 'declined', 'cancelled')),
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    responded_at        TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_team_invitations_invitee_pending
    ON team_invitations (invitee_user_id, status);
CREATE INDEX IF NOT EXISTS idx_team_invitations_team_invitee
    ON team_invitations (team_id, invitee_user_id);