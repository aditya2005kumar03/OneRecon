BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001

CREATE TABLE audit_log (
    id SERIAL NOT NULL, 
    ts TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    username VARCHAR(64) NOT NULL, 
    role VARCHAR(32) NOT NULL, 
    action VARCHAR(64) NOT NULL, 
    entity_type VARCHAR(32) NOT NULL, 
    entity_id VARCHAR(64) NOT NULL, 
    workflow_id INTEGER, 
    details JSONB NOT NULL, 
    justification_source VARCHAR(32), 
    prev_hash VARCHAR(64) NOT NULL, 
    hash VARCHAR(64) NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_audit_log_action ON audit_log (action);

CREATE INDEX ix_audit_log_ts ON audit_log (ts);

CREATE INDEX ix_audit_log_username ON audit_log (username);

CREATE INDEX ix_audit_log_workflow_id ON audit_log (workflow_id);

CREATE TABLE business_rules (
    id SERIAL NOT NULL, 
    code VARCHAR(32) NOT NULL, 
    field VARCHAR(128) NOT NULL, 
    rule_type VARCHAR(32) NOT NULL, 
    param TEXT NOT NULL, 
    message TEXT NOT NULL, 
    severity VARCHAR(16) NOT NULL, 
    active BOOLEAN NOT NULL, 
    applies_to JSONB NOT NULL, 
    created_by VARCHAR(64) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_business_rules_code ON business_rules (code);

CREATE TABLE learned_mappings (
    id SERIAL NOT NULL, 
    source_a VARCHAR(64) NOT NULL, 
    field_a VARCHAR(128) NOT NULL, 
    source_b VARCHAR(64) NOT NULL, 
    field_b VARCHAR(128) NOT NULL, 
    times_confirmed INTEGER NOT NULL, 
    times_rejected INTEGER NOT NULL, 
    needs_mapping_file BOOLEAN NOT NULL, 
    last_mapping_file VARCHAR(256), 
    last_confirmed_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_learned_mappings_source_a ON learned_mappings (source_a);

CREATE INDEX ix_learned_mappings_source_b ON learned_mappings (source_b);

CREATE TABLE mq_messages (
    id SERIAL NOT NULL, 
    topic VARCHAR(128) NOT NULL, 
    payload JSONB NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    consumed_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_mq_messages_topic ON mq_messages (topic);

CREATE TABLE notifications (
    id SERIAL NOT NULL, 
    ts TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    run_id INTEGER, 
    workflow_id INTEGER, 
    level VARCHAR(16) NOT NULL, 
    title VARCHAR(256) NOT NULL, 
    message TEXT NOT NULL, 
    channel VARCHAR(32) NOT NULL, 
    delivered BOOLEAN NOT NULL, 
    detail TEXT NOT NULL, 
    PRIMARY KEY (id)
);

CREATE TABLE outbound_deliveries (
    id SERIAL NOT NULL, 
    run_id INTEGER NOT NULL, 
    method VARCHAR(32) NOT NULL, 
    target VARCHAR(512) NOT NULL, 
    status VARCHAR(32) NOT NULL, 
    detail TEXT NOT NULL, 
    ts TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_outbound_deliveries_run_id ON outbound_deliveries (run_id);

CREATE TABLE tickets (
    id SERIAL NOT NULL, 
    break_id INTEGER NOT NULL, 
    system VARCHAR(32) NOT NULL, 
    ref VARCHAR(64) NOT NULL, 
    url VARCHAR(512) NOT NULL, 
    status VARCHAR(32) NOT NULL, 
    created_by VARCHAR(64) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    payload JSONB NOT NULL, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_tickets_break_id ON tickets (break_id);

CREATE TABLE users (
    id SERIAL NOT NULL, 
    username VARCHAR(64) NOT NULL, 
    full_name VARCHAR(128) NOT NULL, 
    email VARCHAR(256) NOT NULL, 
    role VARCHAR(32) NOT NULL, 
    password_hash VARCHAR(256) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    created_by VARCHAR(64) NOT NULL, 
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_username ON users (username);

CREATE TABLE workflows (
    id SERIAL NOT NULL, 
    name VARCHAR(128) NOT NULL, 
    description TEXT NOT NULL, 
    period VARCHAR(32), 
    status VARCHAR(32) NOT NULL, 
    config JSONB NOT NULL, 
    created_by VARCHAR(64) NOT NULL, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    deleted_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id)
);

CREATE INDEX ix_workflows_name ON workflows (name);

CREATE TABLE data_sources (
    id SERIAL NOT NULL, 
    workflow_id INTEGER NOT NULL, 
    name VARCHAR(64) NOT NULL, 
    position INTEGER NOT NULL, 
    method VARCHAR(32) NOT NULL, 
    config JSONB NOT NULL, 
    status VARCHAR(32) NOT NULL, 
    file_name VARCHAR(256), 
    file_path VARCHAR(512), 
    records INTEGER NOT NULL, 
    columns JSONB NOT NULL, 
    duration_ms INTEGER NOT NULL, 
    ingested_at TIMESTAMP WITHOUT TIME ZONE, 
    dataset_path VARCHAR(512), 
    content_sha256 VARCHAR(64), 
    profile JSONB NOT NULL, 
    validation JSONB NOT NULL, 
    error TEXT, 
    load_count INTEGER NOT NULL, 
    reviewed_by VARCHAR(64), 
    reviewed_at TIMESTAMP WITHOUT TIME ZONE, 
    PRIMARY KEY (id), 
    FOREIGN KEY(workflow_id) REFERENCES workflows (id) ON DELETE CASCADE
);

CREATE INDEX ix_data_sources_workflow_id ON data_sources (workflow_id);

CREATE TABLE mapping_files (
    id SERIAL NOT NULL, 
    workflow_id INTEGER NOT NULL, 
    name VARCHAR(256) NOT NULL, 
    file_path VARCHAR(512) NOT NULL, 
    columns JSONB NOT NULL, 
    rows INTEGER NOT NULL, 
    uploaded_by VARCHAR(64) NOT NULL, 
    uploaded_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(workflow_id) REFERENCES workflows (id) ON DELETE CASCADE
);

CREATE INDEX ix_mapping_files_workflow_id ON mapping_files (workflow_id);

CREATE TABLE recon_runs (
    id SERIAL NOT NULL, 
    workflow_id INTEGER NOT NULL, 
    run_no INTEGER NOT NULL, 
    period VARCHAR(32), 
    status VARCHAR(32) NOT NULL, 
    started_at TIMESTAMP WITHOUT TIME ZONE, 
    finished_at TIMESTAMP WITHOUT TIME ZONE, 
    duration_ms INTEGER NOT NULL, 
    triggered_by VARCHAR(64) NOT NULL, 
    progress VARCHAR(128) NOT NULL, 
    stats JSONB NOT NULL, 
    error TEXT, 
    config_snapshot JSONB NOT NULL, 
    fingerprint VARCHAR(64), 
    report_pdf VARCHAR(512), 
    report_xlsx VARCHAR(512), 
    report_csv VARCHAR(512), 
    PRIMARY KEY (id), 
    FOREIGN KEY(workflow_id) REFERENCES workflows (id) ON DELETE CASCADE
);

CREATE INDEX ix_recon_runs_workflow_id ON recon_runs (workflow_id);

CREATE TABLE breaks (
    id SERIAL NOT NULL, 
    run_id INTEGER NOT NULL, 
    workflow_id INTEGER NOT NULL, 
    code VARCHAR(32) NOT NULL, 
    fingerprint VARCHAR(64) NOT NULL, 
    content_hash VARCHAR(64) NOT NULL, 
    level VARCHAR(16) NOT NULL, 
    category VARCHAR(48) NOT NULL, 
    sub_category VARCHAR(64) NOT NULL, 
    key VARCHAR(128) NOT NULL, 
    dimension VARCHAR(64) NOT NULL, 
    account VARCHAR(64), 
    field VARCHAR(128) NOT NULL, 
    sources JSONB NOT NULL, 
    deviating_source VARCHAR(64), 
    values JSONB NOT NULL, 
    difference NUMERIC(24, 6), 
    difference_pct FLOAT, 
    materiality NUMERIC(24, 6) NOT NULL, 
    risk_score FLOAT NOT NULL, 
    priority VARCHAR(16) NOT NULL, 
    score_breakdown JSONB NOT NULL, 
    ai_root_cause TEXT NOT NULL, 
    ai_confidence FLOAT NOT NULL, 
    ai_recommendation TEXT NOT NULL, 
    ai_evidence JSONB NOT NULL, 
    learned_suggestion JSONB NOT NULL, 
    rules_violated JSONB NOT NULL, 
    status VARCHAR(16) NOT NULL, 
    resolution_cause TEXT, 
    resolution_category VARCHAR(64), 
    cause_source VARCHAR(32), 
    investigator_comment TEXT, 
    submitted_by VARCHAR(64), 
    submitted_at TIMESTAMP WITHOUT TIME ZONE, 
    approver_comment TEXT, 
    decided_by VARCHAR(64), 
    decided_at TIMESTAMP WITHOUT TIME ZONE, 
    ticket_ref VARCHAR(64), 
    ticket_url VARCHAR(512), 
    carried_from INTEGER, 
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES recon_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_breaks_account ON breaks (account);

CREATE INDEX ix_breaks_category ON breaks (category);

CREATE INDEX ix_breaks_code ON breaks (code);

CREATE INDEX ix_breaks_fingerprint ON breaks (fingerprint);

CREATE INDEX ix_breaks_key ON breaks (key);

CREATE INDEX ix_breaks_priority ON breaks (priority);

CREATE INDEX ix_breaks_run_id ON breaks (run_id);

CREATE INDEX ix_breaks_run_status ON breaks (run_id, status);

CREATE INDEX ix_breaks_status ON breaks (status);

CREATE INDEX ix_breaks_workflow_id ON breaks (workflow_id);

CREATE TABLE ingestion_loads (
    id SERIAL NOT NULL, 
    source_id INTEGER NOT NULL, 
    load_no INTEGER NOT NULL, 
    method VARCHAR(32) NOT NULL, 
    origin VARCHAR(512) NOT NULL, 
    content_sha256 VARCHAR(64), 
    records INTEGER NOT NULL, 
    duration_ms INTEGER NOT NULL, 
    status VARCHAR(32) NOT NULL, 
    schema JSONB NOT NULL, 
    profile JSONB NOT NULL, 
    validation_summary JSONB NOT NULL, 
    started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    finished_at TIMESTAMP WITHOUT TIME ZONE, 
    username VARCHAR(64) NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(source_id) REFERENCES data_sources (id) ON DELETE CASCADE
);

CREATE INDEX ix_ingestion_loads_source_id ON ingestion_loads (source_id);

DO $$
DECLARE t text; r text;
BEGIN
  -- Row Level Security on every public table (no policies => no access via Supabase's Data API)
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
  -- Remove the grants Supabase gives its API roles; OneRecon connects as the database owner.
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', r);
    END IF;
  END LOOP;
END $$;;

INSERT INTO alembic_version (version_num) VALUES ('0001') RETURNING alembic_version.version_num;

-- Running upgrade 0001 -> 0002

CREATE TABLE match_links (
    id SERIAL NOT NULL, 
    workflow_id INTEGER NOT NULL, 
    source_id INTEGER NOT NULL, 
    source_key VARCHAR(128) NOT NULL, 
    anchor_key VARCHAR(128) NOT NULL, 
    approved_by VARCHAR(64) NOT NULL, 
    approved_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
    run_id INTEGER, 
    PRIMARY KEY (id), 
    FOREIGN KEY(source_id) REFERENCES data_sources (id) ON DELETE CASCADE, 
    FOREIGN KEY(workflow_id) REFERENCES workflows (id) ON DELETE CASCADE, 
    CONSTRAINT uq_match_links_source_key UNIQUE (workflow_id, source_id, source_key)
);

CREATE INDEX ix_match_links_workflow_id ON match_links (workflow_id);

CREATE TABLE matches (
    id SERIAL NOT NULL, 
    run_id INTEGER NOT NULL, 
    source VARCHAR(64) NOT NULL, 
    source_key VARCHAR(128) NOT NULL, 
    anchor_key VARCHAR(128) NOT NULL, 
    pass VARCHAR(16) NOT NULL, 
    score FLOAT NOT NULL, 
    explanation JSONB NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(run_id) REFERENCES recon_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_matches_run_id ON matches (run_id);

DO $$
DECLARE t text; r text;
BEGIN
  -- Row Level Security on every public table (no policies => no access via Supabase's Data API)
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
  END LOOP;
  -- Remove the grants Supabase gives its API roles; OneRecon connects as the database owner.
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM %I', r);
    END IF;
  END LOOP;
END $$;;

UPDATE alembic_version SET version_num='0002' WHERE alembic_version.version_num = '0001';

COMMIT;

