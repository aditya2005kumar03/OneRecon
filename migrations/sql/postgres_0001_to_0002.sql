BEGIN;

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

