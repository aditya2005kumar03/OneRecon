"""Helpers shared by Alembic migrations."""
from __future__ import annotations

LOCKDOWN_SQL = """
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
END $$;
"""


def lock_down_for_supabase(op) -> None:
    """Call at the end of every migration's upgrade(). No-op outside PostgreSQL."""
    if op.get_context().dialect.name == "postgresql":
        op.execute(LOCKDOWN_SQL)
