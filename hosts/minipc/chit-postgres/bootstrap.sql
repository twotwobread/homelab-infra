-- Run once with psql -X as postgres on a new, dedicated PostgreSQL 16 cluster.
\set ON_ERROR_STOP on
DO $$
BEGIN
  IF current_setting('server_version_num')::int / 10000 <> 16
     OR current_database() <> 'postgres' OR current_user <> 'postgres'
     OR EXISTS (SELECT FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres')
     OR EXISTS (SELECT FROM pg_roles WHERE rolname IN ('chit_migrator', 'chit_api'))
     OR NOT EXISTS (SELECT FROM pg_available_extensions WHERE name = 'pgcrypto') THEN
    RAISE EXCEPTION 'Expected a fresh PostgreSQL 16 cluster with pgcrypto available and no Chit roles';
  END IF;
END $$;

BEGIN;
CREATE ROLE chit_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE chit_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
COMMIT;

CREATE DATABASE chit TEMPLATE template0 ENCODING 'UTF8';
REVOKE ALL ON DATABASE chit FROM PUBLIC;
GRANT CONNECT ON DATABASE chit TO chit_migrator, chit_api;
\connect chit
BEGIN;
CREATE EXTENSION pgcrypto WITH SCHEMA public;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO chit_migrator;
GRANT USAGE ON SCHEMA public TO chit_api;

-- Goose runs as chit_migrator. Configure grants before it creates tables.
ALTER DEFAULT PRIVILEGES FOR ROLE chit_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO chit_api;
ALTER DEFAULT PRIVILEGES FOR ROLE chit_migrator IN SCHEMA public
  GRANT USAGE ON SEQUENCES TO chit_api;
COMMIT;
