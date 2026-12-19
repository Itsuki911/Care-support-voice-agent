-- Phase 0 Test DB bootstrap:
-- Install pgvector into a dedicated trusted schema (`extensions`) managed by admin only,
-- and lock down PUBLIC privileges on the test database and public schema.

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS vector SCHEMA extensions;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE USAGE ON SCHEMA public FROM PUBLIC;
REVOKE CONNECT ON DATABASE agent_test FROM PUBLIC;
REVOKE TEMP ON DATABASE agent_test FROM PUBLIC;
