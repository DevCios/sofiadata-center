#!/bin/sh
set -eu

# =============================================================================
# PostgreSQL 16 Initialization — Separated Least-Privilege Roles (ADR-0003)
# Creates rmm_app role WITHOUT SUPERUSER and WITHOUT BYPASSRLS so PostgreSQL
# Row-Level Security (RLS) is strictly enforced on every runtime transaction.
# =============================================================================

APP_USER="${POSTGRES_APP_USER:-rmm_app}"
APP_PASSWORD="${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD must be set}"

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" \
     --dbname "$POSTGRES_DB" \
     -v app_user="$APP_USER" \
     -v app_password="$APP_PASSWORD" <<-'EOSQL'
    SELECT format(
        'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION',
        :'app_user',
        :'app_password'
    )
    WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_user')\gexec

    CREATE EXTENSION IF NOT EXISTS citext;

    SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'app_user')\gexec
    SELECT format(
        'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO %I',
        current_user,
        :'app_user'
    )\gexec
    SELECT format(
        'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO %I',
        current_user,
        :'app_user'
    )\gexec
EOSQL
